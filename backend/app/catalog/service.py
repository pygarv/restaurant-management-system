"""Catalog logic: validation, effective prices, availability and menu assembly."""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import datetime, time
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog import schemas as s
from app.catalog.models import (
    Category,
    ComboComponent,
    ItemModifierGroup,
    ItemVariant,
    MenuItem,
    ModifierGroup,
    ModifierOption,
    PriceRule,
    Station,
)
from app.core.errors import Unprocessable
from app.core.models import Outlet
from app.db import utcnow


def in_window(now: time, start: time | None, end: time | None) -> bool:
    if start is None or end is None:
        return True
    if start <= end:
        return start <= now <= end
    return now >= start or now <= end  # window that runs past midnight


def availability(item: MenuItem, local_now: time) -> tuple[bool, str | None]:
    if not item.active:
        return False, "inactive"
    if not item.available:
        return False, "sold_out"
    if item.stock_blocked:
        return False, "out_of_stock"
    if not in_window(local_now, item.available_from, item.available_to):
        return False, "not_served_now"
    return True, None


def _rule_applies(rule: PriceRule, channel: str | None, local: datetime) -> bool:
    if not rule.active:
        return False
    if rule.channel and rule.channel != channel:
        return False
    if rule.days is not None and local.weekday() not in rule.days:
        return False
    return in_window(local.time(), rule.start_time, rule.end_time)


def effective_price(
    base: int,
    variant_id: uuid.UUID | None,
    rules: Iterable[PriceRule],
    channel: str | None,
    local: datetime,
) -> int:
    """The most specific matching rule wins; on a tie the lower price wins."""
    best: tuple[int, int] | None = None
    for rule in rules:
        if rule.variant_id is not None and rule.variant_id != variant_id:
            continue
        if not _rule_applies(rule, channel, local):
            continue
        score = (
            (4 if rule.variant_id else 0)
            + (2 if rule.channel else 0)
            + (1 if rule.days is not None else 0)
            + (1 if rule.start_time else 0)
        )
        if best is None or (score, -rule.price) > (best[0], -best[1]):
            best = (score, rule.price)
    return best[1] if best else base


async def outlet_now(
    session: AsyncSession, outlet_id: uuid.UUID, at: datetime | None = None
) -> datetime:
    outlet = await session.get(Outlet, outlet_id)
    zone = ZoneInfo(outlet.timezone if outlet else "Asia/Kolkata")
    return (at or utcnow()).astimezone(zone)


async def hydrate_items(
    session: AsyncSession,
    items: Sequence[MenuItem],
    *,
    channel: str | None = "dine_in",
    local: datetime,
) -> list[s.ItemOut]:
    """Attach variants, modifiers and components, and compute prices and availability."""
    if not items:
        return []
    ids = [i.id for i in items]
    variants: dict[uuid.UUID, list[ItemVariant]] = defaultdict(list)
    for v in await session.scalars(
        select(ItemVariant)
        .where(ItemVariant.item_id.in_(ids), ItemVariant.active.is_(True))
        .order_by(ItemVariant.sort_order, ItemVariant.name)
    ):
        variants[v.item_id].append(v)

    links = (
        await session.execute(
            select(ItemModifierGroup.item_id, ModifierGroup)
            .join(ModifierGroup, ModifierGroup.id == ItemModifierGroup.group_id)
            .where(ItemModifierGroup.item_id.in_(ids), ModifierGroup.active.is_(True))
            .order_by(ItemModifierGroup.sort_order)
        )
    ).all()
    group_ids = {g.id for _, g in links}
    options: dict[uuid.UUID, list[ModifierOption]] = defaultdict(list)
    if group_ids:
        for o in await session.scalars(
            select(ModifierOption)
            .where(ModifierOption.group_id.in_(group_ids), ModifierOption.active.is_(True))
            .order_by(ModifierOption.sort_order, ModifierOption.name)
        ):
            options[o.group_id].append(o)
    groups: dict[uuid.UUID, list[s.ModifierGroupOut]] = defaultdict(list)
    for item_id, g in links:
        out = s.ModifierGroupOut(
            id=g.id,
            name=g.name,
            min_select=g.min_select,
            max_select=g.max_select,
            active=g.active,
            options=[s.OptionOut.model_validate(o) for o in options[g.id]],
        )
        groups[item_id].append(out)

    comps: dict[uuid.UUID, list[s.ComponentOut]] = defaultdict(list)
    for comp, name in (
        await session.execute(
            select(ComboComponent, MenuItem.name)
            .join(MenuItem, MenuItem.id == ComboComponent.item_id)
            .where(ComboComponent.combo_id.in_(ids))
        )
    ).all():
        comps[comp.combo_id].append(
            s.ComponentOut(item_id=comp.item_id, name=name, quantity=comp.quantity)
        )

    rules = (
        await session.scalars(
            select(PriceRule).where(PriceRule.item_id.in_(ids), PriceRule.active.is_(True))
        )
    ).all()
    rules_by_item: dict[uuid.UUID, list[PriceRule]] = defaultdict(list)
    for r in rules:
        rules_by_item[r.item_id].append(r)

    result: list[s.ItemOut] = []
    for item in items:
        orderable, reason = availability(item, local.time())
        item_rules = rules_by_item[item.id]
        v_out = [
            s.VariantOut(
                id=v.id,
                name=v.name,
                price=v.price,
                is_default=v.is_default,
                effective_price=effective_price(v.price, v.id, item_rules, channel, local),
            )
            for v in variants[item.id]
        ]
        result.append(
            s.ItemOut(
                id=item.id,
                category_id=item.category_id,
                station_id=item.station_id,
                kind=item.kind,
                name=item.name,
                description=item.description,
                veg=item.veg,
                image_url=item.image_url,
                price=item.price,
                effective_price=effective_price(item.price, None, item_rules, channel, local),
                tax_rate_bp=item.tax_rate_bp,
                hsn_code=item.hsn_code,
                prep_minutes=item.prep_minutes,
                tags=item.tags,
                allergens=item.allergens,
                available=item.available,
                stock_blocked=item.stock_blocked,
                available_from=item.available_from,
                available_to=item.available_to,
                sort_order=item.sort_order,
                active=item.active,
                orderable=orderable,
                unavailable_reason=reason,
                variants=v_out,
                modifier_groups=groups[item.id],
                components=comps[item.id],
            )
        )
    return result


async def menu_tree(
    session: AsyncSession,
    outlet_id: uuid.UUID,
    *,
    channel: str | None = "dine_in",
    include_inactive: bool = False,
    at: datetime | None = None,
) -> list[s.MenuCategoryOut]:
    local = await outlet_now(session, outlet_id, at)
    cat_q = (
        select(Category)
        .where(Category.outlet_id == outlet_id)
        .order_by(Category.sort_order, Category.name)
    )
    item_q = (
        select(MenuItem)
        .where(MenuItem.outlet_id == outlet_id)
        .order_by(MenuItem.sort_order, MenuItem.name)
    )
    if not include_inactive:
        cat_q = cat_q.where(Category.active.is_(True))
        item_q = item_q.where(MenuItem.active.is_(True))
    cats = (await session.scalars(cat_q)).all()
    items = await hydrate_items(
        session, (await session.scalars(item_q)).all(), channel=channel, local=local
    )
    by_cat: dict[uuid.UUID, list[s.ItemOut]] = defaultdict(list)
    for item in items:
        by_cat[item.category_id].append(item)
    return [
        s.MenuCategoryOut(
            id=c.id, name=c.name, sort_order=c.sort_order, active=c.active, items=by_cat[c.id]
        )
        for c in cats
    ]


# ---- writes ------------------------------------------------------------------------------------


async def _require_owned(
    session: AsyncSession,
    model: type[Category] | type[Station] | type[ModifierGroup],
    ids: Iterable[uuid.UUID],
    outlet_id: uuid.UUID,
    what: str,
) -> None:
    wanted = set(ids)
    if not wanted:
        return
    found = set(
        (
            await session.scalars(
                select(model.id).where(model.id.in_(wanted), model.outlet_id == outlet_id)
            )
        ).all()
    )
    if found != wanted:
        raise Unprocessable(f"Unknown {what}")


async def sync_variants(session: AsyncSession, item: MenuItem, variants: list[s.VariantIn]) -> None:
    if len({v.name.lower() for v in variants}) != len(variants):
        raise Unprocessable("Variant names must be unique")
    if sum(v.is_default for v in variants) > 1:
        raise Unprocessable("Only one variant can be the default")
    existing = {
        v.id: v
        for v in (
            await session.scalars(select(ItemVariant).where(ItemVariant.item_id == item.id))
        ).all()
    }
    keep: set[uuid.UUID] = set()
    for order, v in enumerate(variants):
        row = existing.get(v.id) if v.id else None
        if v.id and row is None:
            raise Unprocessable("Unknown variant")
        if row is None:
            row = ItemVariant(item_id=item.id)
            session.add(row)
        row.name, row.price, row.is_default, row.sort_order, row.active = (
            v.name,
            v.price,
            v.is_default,
            order,
            True,
        )
        await session.flush()
        keep.add(row.id)
    for vid, row in existing.items():
        if vid not in keep:
            row.active = False


async def sync_modifier_groups(
    session: AsyncSession, item: MenuItem, group_ids: list[uuid.UUID]
) -> None:
    await _require_owned(session, ModifierGroup, group_ids, item.outlet_id, "modifier group")
    for link in (
        await session.scalars(select(ItemModifierGroup).where(ItemModifierGroup.item_id == item.id))
    ).all():
        await session.delete(link)
    await session.flush()
    for order, gid in enumerate(dict.fromkeys(group_ids)):
        session.add(ItemModifierGroup(item_id=item.id, group_id=gid, sort_order=order))


async def sync_components(
    session: AsyncSession, item: MenuItem, components: list[s.ComponentIn]
) -> None:
    if item.kind != "combo":
        if components:
            raise Unprocessable("Only combos have components")
        return
    if not components:
        raise Unprocessable("A combo needs at least one component")
    ids = {c.item_id for c in components}
    rows = (
        await session.scalars(
            select(MenuItem).where(MenuItem.id.in_(ids), MenuItem.outlet_id == item.outlet_id)
        )
    ).all()
    if len(rows) != len(ids) or any(r.kind != "dish" for r in rows):
        raise Unprocessable("Combo components must be dishes of this outlet")
    for old in (
        await session.scalars(select(ComboComponent).where(ComboComponent.combo_id == item.id))
    ).all():
        await session.delete(old)
    await session.flush()
    for c in components:
        session.add(ComboComponent(combo_id=item.id, item_id=c.item_id, quantity=c.quantity))


async def sync_options(
    session: AsyncSession, group: ModifierGroup, options: list[s.OptionIn]
) -> None:
    existing = {
        o.id: o
        for o in (
            await session.scalars(select(ModifierOption).where(ModifierOption.group_id == group.id))
        ).all()
    }
    keep: set[uuid.UUID] = set()
    for order, o in enumerate(options):
        row = existing.get(o.id) if o.id else None
        if o.id and row is None:
            raise Unprocessable("Unknown option")
        if row is None:
            row = ModifierOption(group_id=group.id)
            session.add(row)
        row.name, row.price_delta, row.available, row.sort_order, row.active = (
            o.name,
            o.price_delta,
            o.available,
            order,
            True,
        )
        await session.flush()
        keep.add(row.id)
    for oid, row in existing.items():
        if oid not in keep:
            row.active = False


async def check_item_refs(
    session: AsyncSession,
    outlet_id: uuid.UUID,
    category_id: uuid.UUID | None,
    station_id: uuid.UUID | None,
) -> None:
    if category_id:
        await _require_owned(session, Category, [category_id], outlet_id, "category")
    if station_id:
        await _require_owned(session, Station, [station_id], outlet_id, "station")
