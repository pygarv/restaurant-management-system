"""Catalog API for staff."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, Query, UploadFile
from sqlalchemy import select

from app.catalog import schemas as s
from app.catalog import service
from app.catalog.models import (
    Category,
    ItemVariant,
    MenuItem,
    ModifierGroup,
    ModifierOption,
    PriceRule,
    Station,
)
from app.core.audit import audit
from app.core.auth import require
from app.core.crud import apply_patch, get_scoped
from app.core.errors import Unprocessable
from app.core.principals import StaffPrincipal
from app.core.storage import get_storage, new_key
from app.db import SessionDep

router = APIRouter(tags=["catalog"])

Reader = Annotated[StaffPrincipal, Depends(require("catalog.read"))]
Writer = Annotated[StaffPrincipal, Depends(require("catalog.write"))]
Availability = Annotated[StaffPrincipal, Depends(require("catalog.availability"))]

MAX_IMAGE_BYTES = 2 * 1024 * 1024
IMAGE_TYPES = {b"\x89PNG\r\n\x1a\n": ("png", "image/png"), b"\xff\xd8\xff": ("jpg", "image/jpeg")}


def _sniff(data: bytes) -> tuple[str, str] | None:
    for magic, kind in IMAGE_TYPES.items():
        if data.startswith(magic):
            return kind
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp", "image/webp"
    return None


# ---- stations ----------------------------------------------------------------------------------


@router.get("/stations")
async def list_stations(session: SessionDep, p: Reader) -> list[s.StationOut]:
    rows = await session.scalars(
        select(Station)
        .where(Station.outlet_id == p.outlet_id)
        .order_by(Station.sort_order, Station.name)
    )
    return [s.StationOut.model_validate(r) for r in rows]


@router.post("/stations", status_code=201)
async def create_station(body: s.StationIn, session: SessionDep, p: Writer) -> s.StationOut:
    row = Station(outlet_id=p.outlet_id, **body.model_dump())
    session.add(row)
    await session.flush()
    return s.StationOut.model_validate(row)


@router.patch("/stations/{station_id}")
async def update_station(
    station_id: uuid.UUID, body: s.StationPatch, session: SessionDep, p: Writer
) -> s.StationOut:
    row = await get_scoped(session, Station, station_id, p.outlet_id, "Station")
    apply_patch(row, body.model_dump(exclude_unset=True))
    return s.StationOut.model_validate(row)


# ---- categories --------------------------------------------------------------------------------


@router.get("/categories")
async def list_categories(session: SessionDep, p: Reader) -> list[s.CategoryOut]:
    rows = await session.scalars(
        select(Category)
        .where(Category.outlet_id == p.outlet_id)
        .order_by(Category.sort_order, Category.name)
    )
    return [s.CategoryOut.model_validate(r) for r in rows]


@router.post("/categories", status_code=201)
async def create_category(body: s.CategoryIn, session: SessionDep, p: Writer) -> s.CategoryOut:
    row = Category(outlet_id=p.outlet_id, **body.model_dump())
    session.add(row)
    await session.flush()
    return s.CategoryOut.model_validate(row)


@router.patch("/categories/{category_id}")
async def update_category(
    category_id: uuid.UUID, body: s.CategoryPatch, session: SessionDep, p: Writer
) -> s.CategoryOut:
    row = await get_scoped(session, Category, category_id, p.outlet_id, "Category")
    apply_patch(row, body.model_dump(exclude_unset=True))
    return s.CategoryOut.model_validate(row)


# ---- items -------------------------------------------------------------------------------------


async def _one(session: SessionDep, p: StaffPrincipal, item: MenuItem) -> s.ItemOut:
    local = await service.outlet_now(session, p.outlet_id)
    return (await service.hydrate_items(session, [item], channel="dine_in", local=local))[0]


@router.get("/menu")
async def menu(
    session: SessionDep, p: Reader, include_inactive: bool = False
) -> list[s.MenuCategoryOut]:
    return await service.menu_tree(session, p.outlet_id, include_inactive=include_inactive)


@router.get("/menu/items")
async def list_items(
    session: SessionDep,
    p: Reader,
    category_id: uuid.UUID | None = None,
    q: Annotated[str | None, Query(max_length=80)] = None,
    include_inactive: bool = False,
) -> list[s.ItemOut]:
    query = (
        select(MenuItem)
        .where(MenuItem.outlet_id == p.outlet_id)
        .order_by(MenuItem.sort_order, MenuItem.name)
    )
    if category_id:
        query = query.where(MenuItem.category_id == category_id)
    if q:
        query = query.where(MenuItem.name.ilike(f"%{q}%"))
    if not include_inactive:
        query = query.where(MenuItem.active.is_(True))
    local = await service.outlet_now(session, p.outlet_id)
    return await service.hydrate_items(session, (await session.scalars(query)).all(), local=local)


@router.get("/menu/items/{item_id}")
async def get_item(item_id: uuid.UUID, session: SessionDep, p: Reader) -> s.ItemOut:
    return await _one(session, p, await get_scoped(session, MenuItem, item_id, p.outlet_id, "Item"))


@router.post("/menu/items", status_code=201)
async def create_item(body: s.ItemIn, session: SessionDep, p: Writer) -> s.ItemOut:
    await service.check_item_refs(session, p.outlet_id, body.category_id, body.station_id)
    data = body.model_dump(exclude={"variants", "modifier_group_ids", "components"})
    item = MenuItem(outlet_id=p.outlet_id, **data)
    session.add(item)
    await session.flush()
    await service.sync_variants(session, item, body.variants)
    await service.sync_modifier_groups(session, item, body.modifier_group_ids)
    await service.sync_components(session, item, body.components)
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="item.create",
        entity="menu_item",
        entity_id=item.id,
        data={"name": item.name, "price": item.price},
    )
    return await _one(session, p, item)


@router.patch("/menu/items/{item_id}")
async def update_item(
    item_id: uuid.UUID, body: s.ItemPatch, session: SessionDep, p: Writer
) -> s.ItemOut:
    item = await get_scoped(session, MenuItem, item_id, p.outlet_id, "Item")
    data = body.model_dump(exclude_unset=True)
    variants = data.pop("variants", None)
    groups = data.pop("modifier_group_ids", None)
    comps = data.pop("components", None)
    await service.check_item_refs(
        session, p.outlet_id, data.get("category_id"), data.get("station_id")
    )
    before = {"price": item.price, "active": item.active}
    apply_patch(item, data)
    if (item.available_from is None) != (item.available_to is None):
        raise Unprocessable("Set both available_from and available_to, or neither")
    if item.tax_rate_bp not in s.GST_SLABS:
        raise Unprocessable("Unknown GST rate")
    await session.flush()
    if variants is not None:
        await service.sync_variants(session, item, body.variants or [])
    if groups is not None:
        await service.sync_modifier_groups(session, item, groups)
    if comps is not None:
        await service.sync_components(session, item, body.components or [])
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="item.update",
        entity="menu_item",
        entity_id=item.id,
        data={"before": before, "changes": {k: v for k, v in data.items() if k in before}},
    )
    return await _one(session, p, item)


@router.put("/menu/items/{item_id}/availability")
async def set_availability(
    item_id: uuid.UUID, body: s.AvailabilityIn, session: SessionDep, p: Availability
) -> s.ItemOut:
    item = await get_scoped(session, MenuItem, item_id, p.outlet_id, "Item")
    item.available = body.available
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="item.availability",
        entity="menu_item",
        entity_id=item.id,
        data={"available": body.available},
    )
    return await _one(session, p, item)


@router.post("/menu/items/{item_id}/image")
async def upload_image(
    item_id: uuid.UUID, session: SessionDep, p: Writer, file: Annotated[UploadFile, File()]
) -> s.ItemOut:
    item = await get_scoped(session, MenuItem, item_id, p.outlet_id, "Item")
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise Unprocessable("Image is larger than 2 MB")
    kind = _sniff(data)
    if kind is None:
        raise Unprocessable("Only PNG, JPEG and WebP images are accepted")
    ext, content_type = kind
    item.image_url = await get_storage().put(new_key(p.outlet_id, ext), data, content_type)
    return await _one(session, p, item)


# ---- modifier groups ---------------------------------------------------------------------------


async def _group_out(session: SessionDep, group: ModifierGroup) -> s.ModifierGroupOut:
    options = (
        await session.scalars(
            select(ModifierOption)
            .where(ModifierOption.group_id == group.id, ModifierOption.active.is_(True))
            .order_by(ModifierOption.sort_order)
        )
    ).all()
    return s.ModifierGroupOut(
        id=group.id,
        name=group.name,
        min_select=group.min_select,
        max_select=group.max_select,
        active=group.active,
        options=[s.OptionOut.model_validate(o) for o in options],
    )


@router.get("/modifier-groups")
async def list_groups(session: SessionDep, p: Reader) -> list[s.ModifierGroupOut]:
    rows = (
        await session.scalars(
            select(ModifierGroup)
            .where(ModifierGroup.outlet_id == p.outlet_id, ModifierGroup.active.is_(True))
            .order_by(ModifierGroup.name)
        )
    ).all()
    return [await _group_out(session, g) for g in rows]


@router.post("/modifier-groups", status_code=201)
async def create_group(
    body: s.ModifierGroupIn, session: SessionDep, p: Writer
) -> s.ModifierGroupOut:
    group = ModifierGroup(
        outlet_id=p.outlet_id,
        name=body.name,
        min_select=body.min_select,
        max_select=body.max_select,
    )
    session.add(group)
    await session.flush()
    await service.sync_options(session, group, body.options)
    return await _group_out(session, group)


@router.patch("/modifier-groups/{group_id}")
async def update_group(
    group_id: uuid.UUID, body: s.ModifierGroupPatch, session: SessionDep, p: Writer
) -> s.ModifierGroupOut:
    group = await get_scoped(session, ModifierGroup, group_id, p.outlet_id, "Modifier group")
    data = body.model_dump(exclude_unset=True, exclude={"options"})
    apply_patch(group, data)
    if group.max_select < group.min_select:
        raise Unprocessable("min_select cannot exceed max_select")
    if body.options is not None:
        await service.sync_options(session, group, body.options)
    return await _group_out(session, group)


# ---- price rules -------------------------------------------------------------------------------


@router.get("/price-rules")
async def list_rules(
    session: SessionDep, p: Reader, item_id: uuid.UUID | None = None
) -> list[s.PriceRuleOut]:
    q = select(PriceRule).where(PriceRule.outlet_id == p.outlet_id, PriceRule.active.is_(True))
    if item_id:
        q = q.where(PriceRule.item_id == item_id)
    return [s.PriceRuleOut.model_validate(r) for r in await session.scalars(q)]


@router.post("/price-rules", status_code=201)
async def create_rule(body: s.PriceRuleIn, session: SessionDep, p: Writer) -> s.PriceRuleOut:
    item = await get_scoped(session, MenuItem, body.item_id, p.outlet_id, "Item")
    if body.variant_id:
        variant = await session.get(ItemVariant, body.variant_id)
        if variant is None or variant.item_id != item.id:
            raise Unprocessable("That variant does not belong to the item")
    rule = PriceRule(outlet_id=p.outlet_id, **body.model_dump())
    session.add(rule)
    await session.flush()
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="price_rule.create",
        entity="price_rule",
        entity_id=rule.id,
        data=body.model_dump(mode="json"),
    )
    return s.PriceRuleOut.model_validate(rule)


@router.delete("/price-rules/{rule_id}", status_code=204)
async def delete_rule(rule_id: uuid.UUID, session: SessionDep, p: Writer) -> None:
    rule = await get_scoped(session, PriceRule, rule_id, p.outlet_id, "Price rule")
    rule.active = False
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="price_rule.delete",
        entity="price_rule",
        entity_id=rule.id,
    )
