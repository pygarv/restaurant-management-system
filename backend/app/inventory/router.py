"""Inventory API."""

from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from app.catalog.models import MenuItem
from app.core.audit import audit
from app.core.auth import require
from app.core.crud import apply_patch, get_scoped
from app.core.errors import Conflict, Unprocessable
from app.core.models import Outlet
from app.core.principals import StaffPrincipal
from app.core.timeutil import business_date
from app.db import SessionDep
from app.inventory import schemas as s
from app.inventory import service
from app.inventory.models import Ingredient, Purchase, PurchaseLine, StockMovement, Supplier

router = APIRouter(tags=["inventory"])

Reader = Annotated[StaffPrincipal, Depends(require("inventory.read"))]
Writer = Annotated[StaffPrincipal, Depends(require("inventory.write"))]


# ---- suppliers ---------------------------------------------------------------------------------


@router.get("/suppliers")
async def list_suppliers(session: SessionDep, p: Reader) -> list[s.SupplierOut]:
    rows = await session.scalars(
        select(Supplier).where(Supplier.outlet_id == p.outlet_id).order_by(Supplier.name)
    )
    return [s.SupplierOut.model_validate(r, from_attributes=True) for r in rows]


@router.post("/suppliers", status_code=201)
async def create_supplier(data: s.SupplierIn, session: SessionDep, p: Writer) -> s.SupplierOut:
    row = Supplier(outlet_id=p.outlet_id, **data.model_dump())
    session.add(row)
    await session.flush()
    return s.SupplierOut.model_validate(row, from_attributes=True)


@router.patch("/suppliers/{supplier_id}")
async def update_supplier(
    supplier_id: uuid.UUID, data: s.SupplierPatch, session: SessionDep, p: Writer
) -> s.SupplierOut:
    row = await get_scoped(session, Supplier, supplier_id, p.outlet_id, "Supplier")
    apply_patch(row, data.model_dump(exclude_unset=True))
    return s.SupplierOut.model_validate(row, from_attributes=True)


# ---- ingredients -------------------------------------------------------------------------------


@router.get("/ingredients")
async def list_ingredients(
    session: SessionDep, p: Reader, low_only: bool = False, include_inactive: bool = False
) -> list[s.IngredientOut]:
    q = select(Ingredient).where(Ingredient.outlet_id == p.outlet_id)
    if not include_inactive:
        q = q.where(Ingredient.active.is_(True))
    out = [service.ingredient_out(r) for r in await session.scalars(q.order_by(Ingredient.name))]
    return [i for i in out if i.low] if low_only else out


@router.post("/ingredients", status_code=201)
async def create_ingredient(
    data: s.IngredientIn, session: SessionDep, p: Writer
) -> s.IngredientOut:
    values = data.model_dump()
    row = Ingredient(
        outlet_id=p.outlet_id,
        **{k: service.dec(v) if isinstance(v, float) else v for k, v in values.items()},
    )
    session.add(row)
    await session.flush()
    return service.ingredient_out(row)


@router.patch("/ingredients/{ingredient_id}")
async def update_ingredient(
    ingredient_id: uuid.UUID, data: s.IngredientPatch, session: SessionDep, p: Writer
) -> s.IngredientOut:
    row = await service.get_ingredient(session, p.outlet_id, ingredient_id)
    changes = {
        k: service.dec(v) if isinstance(v, float) else v
        for k, v in data.model_dump(exclude_unset=True).items()
    }
    apply_patch(row, changes)
    return service.ingredient_out(row)


@router.post("/ingredients/{ingredient_id}/adjust")
async def adjust_stock(
    ingredient_id: uuid.UUID, data: s.AdjustIn, session: SessionDep, p: Writer
) -> s.IngredientOut:
    """Opening stock or a correction, with a written reason."""
    row = await service.adjust(
        session, p.outlet_id, ingredient_id, data.delta, data.note, p.user_id
    )
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="stock.adjust",
        entity="ingredient",
        entity_id=row.id,
        data={"delta": data.delta, "note": data.note},
    )
    return service.ingredient_out(row)


@router.get("/ingredients/{ingredient_id}/recipe")
async def get_ingredient_recipe(
    ingredient_id: uuid.UUID, session: SessionDep, p: Reader
) -> s.RecipeOut:
    await service.get_ingredient(session, p.outlet_id, ingredient_id)
    return await service.recipe_out(session, p.outlet_id, "ingredient", ingredient_id)


@router.put("/ingredients/{ingredient_id}/recipe")
async def put_ingredient_recipe(
    ingredient_id: uuid.UUID, data: s.RecipeIn, session: SessionDep, p: Writer
) -> s.RecipeOut:
    ing = await service.get_ingredient(session, p.outlet_id, ingredient_id)
    if ing.kind != "prepared":
        raise Conflict("Only a prepared ingredient has a recipe")
    await service.set_recipe(session, p.outlet_id, "ingredient", ing.id, data.lines)
    return await service.recipe_out(session, p.outlet_id, "ingredient", ing.id)


# ---- dish recipes ------------------------------------------------------------------------------


@router.get("/menu/items/{item_id}/recipe")
async def get_recipe(item_id: uuid.UUID, session: SessionDep, p: Reader) -> s.RecipeOut:
    await get_scoped(session, MenuItem, item_id, p.outlet_id, "Item")
    return await service.recipe_out(session, p.outlet_id, "item", item_id)


@router.put("/menu/items/{item_id}/recipe")
async def put_recipe(
    item_id: uuid.UUID, data: s.RecipeIn, session: SessionDep, p: Writer
) -> s.RecipeOut:
    item = await get_scoped(session, MenuItem, item_id, p.outlet_id, "Item")
    await service.set_recipe(session, p.outlet_id, "item", item.id, data.lines)
    return await service.recipe_out(session, p.outlet_id, "item", item.id)


# ---- purchases, wastage, counts ----------------------------------------------------------------


async def _today(session: SessionDep, p: StaffPrincipal) -> date:
    outlet = await session.get(Outlet, p.outlet_id)
    return business_date(outlet.timezone if outlet else "Asia/Kolkata")


@router.post("/purchases", status_code=201)
async def create_purchase(data: s.PurchaseIn, session: SessionDep, p: Writer) -> s.PurchaseOut:
    row = await service.receive_purchase(
        session, p.outlet_id, data, p.user_id, await _today(session, p)
    )
    return _purchase_out(row, data.lines)


def _purchase_out(row: Purchase, lines: list[s.PurchaseLineIn]) -> s.PurchaseOut:
    return s.PurchaseOut(
        id=row.id,
        supplier_id=row.supplier_id,
        invoice_no=row.invoice_no,
        received_on=row.received_on,
        total=row.total,
        note=row.note,
        lines=lines,
    )


@router.get("/purchases")
async def list_purchases(
    session: SessionDep, p: Reader, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[s.PurchaseOut]:
    rows = (
        await session.scalars(
            select(Purchase)
            .where(Purchase.outlet_id == p.outlet_id)
            .order_by(Purchase.created_at.desc())
            .limit(limit)
        )
    ).all()
    lines: dict[uuid.UUID, list[s.PurchaseLineIn]] = {r.id: [] for r in rows}
    if rows:
        for line in await session.scalars(
            select(PurchaseLine).where(PurchaseLine.purchase_id.in_(list(lines)))
        ):
            lines[line.purchase_id].append(
                s.PurchaseLineIn(
                    ingredient_id=line.ingredient_id, quantity=float(line.quantity), cost=line.cost
                )
            )
    return [_purchase_out(r, lines[r.id]) for r in rows]


@router.post("/inventory/wastage", status_code=201)
async def wastage(data: s.WastageIn, session: SessionDep, p: Writer) -> s.IngredientOut:
    row = await service.record_wastage(session, p.outlet_id, data, p.user_id)
    return service.ingredient_out(row)


@router.post("/inventory/counts", status_code=201)
async def stock_count(data: s.CountIn, session: SessionDep, p: Writer) -> list[s.CountVariance]:
    report = await service.record_count(session, p.outlet_id, data, p.user_id)
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="stock.count",
        entity="stock_count",
        data={"lines": len(report), "value": sum(r.value for r in report)},
    )
    return report


@router.get("/inventory/movements")
async def movements(
    session: SessionDep,
    p: Reader,
    ingredient_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[s.MovementOut]:
    q = select(StockMovement).where(StockMovement.outlet_id == p.outlet_id)
    if ingredient_id:
        q = q.where(StockMovement.ingredient_id == ingredient_id)
    rows = await session.scalars(q.order_by(StockMovement.id.desc()).limit(limit))
    return [
        s.MovementOut(
            id=r.id,
            ingredient_id=r.ingredient_id,
            delta=float(r.delta),
            balance_after=float(r.balance_after),
            reason=r.reason,
            note=r.note,
            created_at=r.created_at,
        )
        for r in rows
    ]


# ---- reports -----------------------------------------------------------------------------------


@router.get("/inventory/food-cost")
async def food_cost(session: SessionDep, p: Reader) -> list[s.FoodCostRow]:
    return await service.food_cost(session, p.outlet_id)


@router.get("/inventory/consumption")
async def consumption(
    session: SessionDep, p: Reader, start: date, end: date
) -> list[s.ConsumptionRow]:
    if end < start:
        raise Unprocessable("The end date is before the start date")
    outlet = await session.get(Outlet, p.outlet_id)
    zone = ZoneInfo(outlet.timezone if outlet else "Asia/Kolkata")
    first = datetime.combine(start, time(), tzinfo=zone)
    last = datetime.combine(end + timedelta(days=1), time(), tzinfo=zone)
    return await service.consumption(session, p.outlet_id, first, last)
