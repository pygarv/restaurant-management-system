"""Inventory logic: recipe expansion, stock movements, deduction from orders, auto sold-out."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.models import ComboComponent, ItemVariant, MenuItem
from app.core import flags, hooks
from app.core.errors import NotFound, Unprocessable
from app.core.realtime import emit
from app.inventory import schemas as s
from app.inventory.models import (
    Ingredient,
    ItemDeduction,
    Purchase,
    PurchaseLine,
    RecipeLine,
    StockCount,
    StockCountLine,
    StockMovement,
)
from app.orders.models import Order, OrderItem

MAX_DEPTH = 8


def dec(value: float | Decimal | str) -> Decimal:
    return Decimal(str(value))


def alerts_channel(outlet_id: uuid.UUID) -> str:
    return f"outlet:{outlet_id}:alerts"


# ---- the recipe book ---------------------------------------------------------------------------


class Book:
    """Every ingredient, recipe and combo of an outlet, loaded once per operation."""

    def __init__(self) -> None:
        self.ingredients: dict[uuid.UUID, Ingredient] = {}
        self.lines: dict[tuple[str, uuid.UUID], list[RecipeLine]] = defaultdict(list)
        self.combos: dict[uuid.UUID, list[ComboComponent]] = defaultdict(list)
        self.variants: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
        self.items: dict[uuid.UUID, MenuItem] = {}

    @classmethod
    async def load(cls, session: AsyncSession, outlet_id: uuid.UUID) -> Book:
        book = cls()
        for ing in await session.scalars(
            select(Ingredient).where(Ingredient.outlet_id == outlet_id)
        ):
            book.ingredients[ing.id] = ing
        for line in await session.scalars(
            select(RecipeLine).where(RecipeLine.outlet_id == outlet_id)
        ):
            book.lines[(line.owner_type, line.owner_id)].append(line)
        for item in await session.scalars(select(MenuItem).where(MenuItem.outlet_id == outlet_id)):
            book.items[item.id] = item
        ids = list(book.items)
        if ids:
            for comp in await session.scalars(
                select(ComboComponent).where(ComboComponent.combo_id.in_(ids))
            ):
                book.combos[comp.combo_id].append(comp)
            for v in await session.scalars(
                select(ItemVariant).where(
                    ItemVariant.item_id.in_(ids), ItemVariant.active.is_(True)
                )
            ):
                book.variants[v.item_id].append(v.id)
        return book

    def _item_lines(self, item_id: uuid.UUID, variant_id: uuid.UUID | None) -> list[RecipeLine]:
        rows = self.lines.get(("item", item_id), [])
        specific = [r for r in rows if variant_id and r.variant_id == variant_id]
        return specific or [r for r in rows if r.variant_id is None]

    def needs(
        self,
        item_id: uuid.UUID,
        variant_id: uuid.UUID | None,
        quantity: Decimal,
        depth: int = 0,
    ) -> dict[uuid.UUID, Decimal]:
        """Raw ingredients one order line takes from stock. Empty if the dish has no recipe."""
        if depth > MAX_DEPTH:
            raise Unprocessable("Recipes are nested too deeply or loop back on themselves")
        out: dict[uuid.UUID, Decimal] = defaultdict(Decimal)
        item = self.items.get(item_id)
        if item is not None and item.kind == "combo":
            for comp in self.combos.get(item_id, []):
                self._merge(
                    out, self.needs(comp.item_id, None, quantity * comp.quantity, depth + 1)
                )
            return out
        for line in self._item_lines(item_id, variant_id):
            self._merge(out, self.expand(line.ingredient_id, line.quantity * quantity, depth + 1))
        return out

    def expand(
        self, ingredient_id: uuid.UUID, quantity: Decimal, depth: int = 0
    ) -> dict[uuid.UUID, Decimal]:
        if depth > MAX_DEPTH:
            raise Unprocessable("Recipes are nested too deeply or loop back on themselves")
        ing = self.ingredients.get(ingredient_id)
        if ing is None:
            return {}
        if ing.kind == "raw":
            return {ingredient_id: quantity}
        out: dict[uuid.UUID, Decimal] = defaultdict(Decimal)
        for line in self.lines.get(("ingredient", ingredient_id), []):
            part = line.quantity * quantity / ing.yield_qty
            self._merge(out, self.expand(line.ingredient_id, part, depth + 1))
        return out

    @staticmethod
    def _merge(into: dict[uuid.UUID, Decimal], more: dict[uuid.UUID, Decimal]) -> None:
        for key, value in more.items():
            into[key] += value

    def scenarios(self, item_id: uuid.UUID) -> list[dict[uuid.UUID, Decimal]]:
        """What one portion needs for each size. Sold out only when every size is short."""
        return [self.needs(item_id, v, Decimal(1)) for v in self.sizes(item_id)]

    def sizes(self, item_id: uuid.UUID) -> list[uuid.UUID | None]:
        found: list[uuid.UUID | None] = list(self.variants.get(item_id, []))
        return found or [None]

    def has_recipe(self, item_id: uuid.UUID) -> bool:
        item = self.items.get(item_id)
        if item and item.kind == "combo":
            return any(self.has_recipe(c.item_id) for c in self.combos.get(item_id, []))
        return bool(self.lines.get(("item", item_id)))

    def unit_cost_of(self, needs: dict[uuid.UUID, Decimal]) -> Decimal:
        return sum((q * self.ingredients[i].unit_cost for i, q in needs.items()), Decimal(0))


def check_no_cycle(book: Book, owner: uuid.UUID, ingredient_ids: list[uuid.UUID]) -> None:
    """A prepared ingredient must not contain itself, directly or through others."""
    stack, seen = list(ingredient_ids), set()
    while stack:
        current = stack.pop()
        if current == owner:
            raise Unprocessable("A prepared ingredient cannot contain itself")
        if current in seen:
            continue
        seen.add(current)
        stack.extend(line.ingredient_id for line in book.lines.get(("ingredient", current), []))


# ---- stock movements ---------------------------------------------------------------------------


async def get_ingredient(
    session: AsyncSession, outlet_id: uuid.UUID, ingredient_id: uuid.UUID, *, lock: bool = False
) -> Ingredient:
    row = await session.get(Ingredient, ingredient_id, with_for_update=lock)
    if row is None or row.outlet_id != outlet_id:
        raise NotFound("Ingredient not found")
    return row


def is_low(ing: Ingredient) -> bool:
    return ing.low_threshold > 0 and ing.stock <= ing.low_threshold


async def move(
    session: AsyncSession,
    ing: Ingredient,
    delta: Decimal,
    reason: str,
    *,
    ref: tuple[str, str] | None = None,
    unit_cost: Decimal | None = None,
    note: str | None = None,
    by: uuid.UUID | None = None,
) -> StockMovement:
    """Change stock and log it. The row must already be locked by the caller when concurrent."""
    if ing.kind != "raw":
        raise Unprocessable(f"{ing.name} is prepared from other ingredients and is not stocked")
    was_low = is_low(ing)
    ing.stock = ing.stock + delta
    row = StockMovement(
        outlet_id=ing.outlet_id,
        ingredient_id=ing.id,
        delta=delta,
        balance_after=ing.stock,
        reason=reason,
        ref_type=ref[0] if ref else None,
        ref_id=ref[1] if ref else None,
        unit_cost=unit_cost,
        note=note,
        created_by=by,
    )
    session.add(row)
    await session.flush()
    if is_low(ing) and not was_low:
        data = {"ingredient_id": str(ing.id), "name": ing.name, "stock": float(ing.stock)}
        await emit(session, ing.outlet_id, alerts_channel(ing.outlet_id), "stock.low", data)
        await hooks.fire("stock.low", session, ingredient=ing)
    return row


async def lock_ingredients(
    session: AsyncSession, outlet_id: uuid.UUID, ids: list[uuid.UUID]
) -> dict[uuid.UUID, Ingredient]:
    """Lock in id order so two orders never wait on each other in a circle."""
    rows = await session.scalars(
        select(Ingredient)
        .where(Ingredient.outlet_id == outlet_id, Ingredient.id.in_(ids))
        .order_by(Ingredient.id)
        .with_for_update()
    )
    return {r.id: r for r in rows}


# ---- availability ------------------------------------------------------------------------------


async def refresh_availability(
    session: AsyncSession, outlet_id: uuid.UUID, changed: set[uuid.UUID]
) -> None:
    """Block dishes whose ingredients ran short and unblock them when stock is back."""
    if not changed or not await flags.is_enabled(session, outlet_id, "auto_sold_out"):
        return
    book = await Book.load(session, outlet_id)
    for item_id, item in book.items.items():
        if not book.has_recipe(item_id):
            continue
        scenarios = book.scenarios(item_id)
        if not any(set(sc) & changed for sc in scenarios):
            continue
        blocked = all(
            any(book.ingredients[i].stock < q for i, q in sc.items() if i in book.ingredients)
            for sc in scenarios
        )
        if blocked != item.stock_blocked:
            item.stock_blocked = blocked
            await emit(
                session,
                outlet_id,
                alerts_channel(outlet_id),
                "item.stock_blocked" if blocked else "item.stock_restored",
                {"item_id": str(item.id), "name": item.name},
            )


# ---- deduction from orders ---------------------------------------------------------------------


async def deduct_item(session: AsyncSession, outlet_id: uuid.UUID, item: OrderItem) -> None:
    if item.menu_item_id is None:
        return
    if await session.get(ItemDeduction, item.id) is not None:
        return
    book = await Book.load(session, outlet_id)
    needs = book.needs(item.menu_item_id, item.variant_id, Decimal(item.quantity))
    if not needs:
        return
    locked = await lock_ingredients(session, outlet_id, list(needs))
    for ingredient_id in sorted(needs, key=str):
        await move(
            session,
            locked[ingredient_id],
            -needs[ingredient_id],
            "sale",
            ref=("order_item", str(item.id)),
        )
    session.add(
        ItemDeduction(
            order_item_id=item.id,
            outlet_id=outlet_id,
            lines=[{"ingredient_id": str(i), "quantity": str(q)} for i, q in needs.items()],
        )
    )
    await refresh_availability(session, outlet_id, set(needs))


async def restore_item(session: AsyncSession, outlet_id: uuid.UUID, item: OrderItem) -> None:
    record = await session.get(ItemDeduction, item.id)
    if record is None:
        return
    ids = [uuid.UUID(line["ingredient_id"]) for line in record.lines]
    locked = await lock_ingredients(session, outlet_id, ids)
    for line in record.lines:
        await move(
            session,
            locked[uuid.UUID(line["ingredient_id"])],
            dec(line["quantity"]),
            "sale_reversal",
            ref=("order_item", str(item.id)),
        )
    await session.delete(record)
    await refresh_availability(session, outlet_id, set(ids))


async def _deduct_on(session: AsyncSession, outlet_id: uuid.UUID, stage: str) -> bool:
    if not await flags.is_enabled(session, outlet_id, "inventory"):
        return False
    return str(await flags.get_setting(session, outlet_id, "inventory.deduct_on")) == stage


@hooks.on("order.placed")
async def on_placed(session: AsyncSession, *, order: Order, items: list[OrderItem]) -> None:
    if await _deduct_on(session, order.outlet_id, "placed"):
        for item in items:
            await deduct_item(session, order.outlet_id, item)


@hooks.on("order.accepted")
async def on_accepted(session: AsyncSession, *, order: Order, items: list[OrderItem]) -> None:
    if await _deduct_on(session, order.outlet_id, "accepted"):
        for item in items:
            await deduct_item(session, order.outlet_id, item)


@hooks.on("order_item.served")
async def on_served(session: AsyncSession, *, order: Order, item: OrderItem) -> None:
    if await _deduct_on(session, order.outlet_id, "served"):
        await deduct_item(session, order.outlet_id, item)


@hooks.on("order_item.cancelled")
async def on_cancelled(session: AsyncSession, *, order: Order, item: OrderItem, was: str) -> None:
    await restore_item(session, order.outlet_id, item)


# ---- purchases, wastage, counts ----------------------------------------------------------------


async def receive_purchase(
    session: AsyncSession, outlet_id: uuid.UUID, data: s.PurchaseIn, by: uuid.UUID, today: date
) -> Purchase:
    ids = [line.ingredient_id for line in data.lines]
    locked = await lock_ingredients(session, outlet_id, ids)
    if set(ids) - set(locked):
        raise Unprocessable("One of the ingredients does not exist")
    purchase = Purchase(
        outlet_id=outlet_id,
        supplier_id=data.supplier_id,
        invoice_no=data.invoice_no,
        received_on=data.received_on or today,
        note=data.note,
        total=sum(line.cost for line in data.lines),
        created_by=by,
    )
    session.add(purchase)
    await session.flush()
    for line in data.lines:
        ing, qty = locked[line.ingredient_id], dec(line.quantity)
        line_cost = Decimal(line.cost) / qty
        if ing.stock > 0:
            ing.unit_cost = (ing.stock * ing.unit_cost + Decimal(line.cost)) / (ing.stock + qty)
        else:
            ing.unit_cost = line_cost
        await move(
            session,
            ing,
            qty,
            "purchase",
            ref=("purchase", str(purchase.id)),
            unit_cost=line_cost,
            by=by,
        )
        session.add(
            PurchaseLine(
                purchase_id=purchase.id, ingredient_id=ing.id, quantity=qty, cost=line.cost
            )
        )
    await refresh_availability(session, outlet_id, set(ids))
    return purchase


async def record_wastage(
    session: AsyncSession, outlet_id: uuid.UUID, data: s.WastageIn, by: uuid.UUID
) -> Ingredient:
    ing = await get_ingredient(session, outlet_id, data.ingredient_id, lock=True)
    await move(session, ing, -dec(data.quantity), "wastage", note=data.reason, by=by)
    await refresh_availability(session, outlet_id, {ing.id})
    return ing


async def adjust(
    session: AsyncSession,
    outlet_id: uuid.UUID,
    ingredient_id: uuid.UUID,
    delta: float,
    note: str,
    by: uuid.UUID,
) -> Ingredient:
    if delta == 0:
        raise Unprocessable("The change cannot be zero")
    ing = await get_ingredient(session, outlet_id, ingredient_id, lock=True)
    await move(session, ing, dec(delta), "adjust", note=note, by=by)
    await refresh_availability(session, outlet_id, {ing.id})
    return ing


async def record_count(
    session: AsyncSession, outlet_id: uuid.UUID, data: s.CountIn, by: uuid.UUID
) -> list[s.CountVariance]:
    ids = [line.ingredient_id for line in data.lines]
    if len(set(ids)) != len(ids):
        raise Unprocessable("Each ingredient can be counted once")
    locked = await lock_ingredients(session, outlet_id, ids)
    if set(ids) - set(locked):
        raise Unprocessable("One of the ingredients does not exist")
    count = StockCount(outlet_id=outlet_id, note=data.note, created_by=by)
    session.add(count)
    await session.flush()
    report: list[s.CountVariance] = []
    for line in data.lines:
        ing, counted = locked[line.ingredient_id], dec(line.counted)
        expected = ing.stock
        session.add(
            StockCountLine(
                count_id=count.id, ingredient_id=ing.id, expected=expected, counted=counted
            )
        )
        diff = counted - expected
        if diff != 0:
            await move(session, ing, diff, "count_adjust", ref=("count", str(count.id)), by=by)
        report.append(
            s.CountVariance(
                ingredient_id=ing.id,
                name=ing.name,
                expected=float(expected),
                counted=float(counted),
                variance=float(diff),
                value=float(diff * ing.unit_cost),
            )
        )
    await refresh_availability(session, outlet_id, set(ids))
    return report


# ---- recipes -----------------------------------------------------------------------------------


async def set_recipe(
    session: AsyncSession,
    outlet_id: uuid.UUID,
    owner_type: str,
    owner_id: uuid.UUID,
    lines: list[s.RecipeLineIn],
) -> None:
    book = await Book.load(session, outlet_id)
    for line in lines:
        if line.ingredient_id not in book.ingredients:
            raise Unprocessable("One of the ingredients does not exist")
        if owner_type == "ingredient" and line.variant_id:
            raise Unprocessable("Prepared ingredients have no sizes")
    if owner_type == "ingredient":
        check_no_cycle(book, owner_id, [line.ingredient_id for line in lines])
    else:
        valid = set(book.variants.get(owner_id, []))
        if any(line.variant_id and line.variant_id not in valid for line in lines):
            raise Unprocessable("A size on the recipe does not belong to this dish")
    for old in book.lines.get((owner_type, owner_id), []):
        await session.delete(old)
    await session.flush()
    for line in lines:
        session.add(
            RecipeLine(
                outlet_id=outlet_id,
                owner_type=owner_type,
                owner_id=owner_id,
                variant_id=line.variant_id,
                ingredient_id=line.ingredient_id,
                quantity=dec(line.quantity),
            )
        )
    await session.flush()
    await refresh_availability(session, outlet_id, {line.ingredient_id for line in lines})


async def recipe_out(
    session: AsyncSession, outlet_id: uuid.UUID, owner_type: str, owner_id: uuid.UUID
) -> s.RecipeOut:
    book = await Book.load(session, outlet_id)
    rows = book.lines.get((owner_type, owner_id), [])
    out = [
        s.RecipeLineOut(
            ingredient_id=r.ingredient_id,
            ingredient_name=book.ingredients[r.ingredient_id].name,
            unit=book.ingredients[r.ingredient_id].unit,
            quantity=float(r.quantity),
            variant_id=r.variant_id,
            cost=float(
                book.unit_cost_of(book.expand(r.ingredient_id, r.quantity)),
            ),
        )
        for r in rows
    ]
    default_lines = [x for x in out if x.variant_id is None]
    return s.RecipeOut(lines=out, cost=sum(x.cost for x in default_lines))


# ---- reports -----------------------------------------------------------------------------------


async def food_cost(session: AsyncSession, outlet_id: uuid.UUID) -> list[s.FoodCostRow]:
    book = await Book.load(session, outlet_id)
    prices = {
        v.item_id: v.price
        for v in await session.scalars(
            select(ItemVariant).where(
                ItemVariant.is_default.is_(True), ItemVariant.active.is_(True)
            )
        )
    }
    rows: list[s.FoodCostRow] = []
    for item_id, item in sorted(book.items.items(), key=lambda kv: kv[1].name):
        if not item.active or not book.has_recipe(item_id):
            continue
        default_variant = book.sizes(item_id)[0]
        cost = book.unit_cost_of(book.needs(item_id, default_variant, Decimal(1)))
        price = prices.get(item_id, item.price)
        rows.append(
            s.FoodCostRow(
                item_id=item_id,
                name=item.name,
                price=price,
                cost=round(float(cost), 2),
                margin_percent=round((price - float(cost)) / price * 100, 1) if price else None,
            )
        )
    return rows


async def consumption(
    session: AsyncSession, outlet_id: uuid.UUID, start: datetime, end: datetime
) -> list[s.ConsumptionRow]:
    moves = await session.execute(
        select(StockMovement.ingredient_id, StockMovement.reason, StockMovement.delta).where(
            StockMovement.outlet_id == outlet_id,
            StockMovement.reason.in_(["sale", "sale_reversal", "wastage"]),
            StockMovement.created_at >= start,
            StockMovement.created_at < end,
        )
    )
    used: dict[uuid.UUID, Decimal] = defaultdict(Decimal)
    wasted: dict[uuid.UUID, Decimal] = defaultdict(Decimal)
    for ingredient_id, reason, delta in moves.all():
        (wasted if reason == "wastage" else used)[ingredient_id] += -delta
    ings = {
        i.id: i
        for i in await session.scalars(select(Ingredient).where(Ingredient.outlet_id == outlet_id))
    }
    return sorted(
        (
            s.ConsumptionRow(
                ingredient_id=i,
                name=ings[i].name,
                unit=ings[i].unit,
                used=float(used[i]),
                wasted=float(wasted[i]),
                cost=float((used[i] + wasted[i]) * ings[i].unit_cost),
            )
            for i in set(used) | set(wasted)
            if i in ings
        ),
        key=lambda r: -r.cost,
    )


def ingredient_out(row: Ingredient) -> s.IngredientOut:
    return s.IngredientOut(
        id=row.id,
        name=row.name,
        unit=row.unit,
        kind=row.kind,
        stock=float(row.stock),
        low_threshold=float(row.low_threshold),
        unit_cost=float(row.unit_cost),
        yield_qty=float(row.yield_qty),
        supplier_id=row.supplier_id,
        active=row.active,
        low=is_low(row),
    )
