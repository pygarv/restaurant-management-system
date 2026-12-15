"""Order logic: building lines from the menu, the status lifecycle, requests and feedback."""

from __future__ import annotations

import itertools
import uuid
from collections import defaultdict
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog import service as catalog
from app.catalog.models import (
    ItemModifierGroup,
    ItemVariant,
    MenuItem,
    ModifierGroup,
    ModifierOption,
    PriceRule,
)
from app.core import flags, hooks
from app.core.errors import Conflict, NotFound, TooManyRequests, Unprocessable
from app.core.numbering import next_number
from app.core.realtime import emit
from app.db import utcnow
from app.floor.models import SeatingSession, Table
from app.orders import schemas as s
from app.orders.models import Feedback, GuestRequest, Order, OrderEvent, OrderItem

ORDER_FLOW = ["placed", "accepted", "preparing", "ready", "served"]
NEXT_STATUS = dict(itertools.pairwise(ORDER_FLOW))
STAMP = {
    "accepted": "accepted_at",
    "preparing": "preparing_at",
    "ready": "ready_at",
    "served": "served_at",
}
CANCELLABLE = {"placed", "accepted", "preparing", "ready"}
FROZEN_ORDER = {"billed", "paid", "cancelled"}


def channel(outlet_id: uuid.UUID, topic: str) -> str:
    return f"outlet:{outlet_id}:{topic}"


def guest_channel(session_id: uuid.UUID | None) -> str | None:
    return f"session:{session_id}" if session_id else None


# ---- building an order -------------------------------------------------------------------------


async def build_items(
    session: AsyncSession, outlet_id: uuid.UUID, lines: list[s.OrderLineIn], order_channel: str
) -> list[OrderItem]:
    """Validate every line against the live menu and snapshot name, price and tax."""
    item_ids = {line.item_id for line in lines}
    items = {
        m.id: m
        for m in await session.scalars(
            select(MenuItem).where(MenuItem.id.in_(item_ids), MenuItem.outlet_id == outlet_id)
        )
    }
    variants = await _by_item(session, ItemVariant, item_ids)
    rules = await _by_item(session, PriceRule, item_ids)
    groups = await _groups_by_item(session, item_ids)
    local = await catalog.outlet_now(session, outlet_id)
    built: list[OrderItem] = []
    for line in lines:
        item = items.get(line.item_id)
        if item is None:
            raise Unprocessable("One of the dishes is no longer on the menu")
        ok, reason = catalog.availability(item, local.time())
        if not ok:
            raise Unprocessable(
                f"{item.name} is not available right now", code=reason or "not_available"
            )
        variant = _pick_variant(item, line.variant_id, variants.get(item.id, []))
        modifiers, extra = _pick_modifiers(item, line.modifier_option_ids, groups.get(item.id, []))
        base = variant.price if variant else item.price
        unit = catalog.effective_price(
            base, variant.id if variant else None, rules.get(item.id, []), order_channel, local
        )
        built.append(
            OrderItem(
                outlet_id=outlet_id,
                menu_item_id=item.id,
                variant_id=variant.id if variant else None,
                station_id=item.station_id,
                name=item.name,
                variant_name=variant.name if variant else None,
                quantity=line.quantity,
                unit_price=unit,
                modifiers=modifiers,
                modifiers_total=extra,
                line_total=(unit + extra) * line.quantity,
                tax_rate_bp=item.tax_rate_bp,
                hsn_code=item.hsn_code,
                note=line.note,
            )
        )
    return built


async def _by_item[M: (ItemVariant, PriceRule)](
    session: AsyncSession, model: type[M], item_ids: set[uuid.UUID]
) -> dict[uuid.UUID, list[M]]:
    out: dict[uuid.UUID, list[M]] = defaultdict(list)
    for row in await session.scalars(select(model).where(model.item_id.in_(item_ids))):
        out[row.item_id].append(row)
    return out


class _Group:
    def __init__(self, group: ModifierGroup, options: list[ModifierOption]) -> None:
        self.group = group
        self.options = {o.id: o for o in options if o.active and o.available}


async def _groups_by_item(
    session: AsyncSession, item_ids: set[uuid.UUID]
) -> dict[uuid.UUID, list[_Group]]:
    links = (
        await session.execute(
            select(ItemModifierGroup.item_id, ModifierGroup)
            .join(ModifierGroup, ModifierGroup.id == ItemModifierGroup.group_id)
            .where(ItemModifierGroup.item_id.in_(item_ids), ModifierGroup.active.is_(True))
        )
    ).all()
    group_ids = {g.id for _, g in links}
    options: dict[uuid.UUID, list[ModifierOption]] = defaultdict(list)
    if group_ids:
        for o in await session.scalars(
            select(ModifierOption).where(ModifierOption.group_id.in_(group_ids))
        ):
            options[o.group_id].append(o)
    out: dict[uuid.UUID, list[_Group]] = defaultdict(list)
    for item_id, group in links:
        out[item_id].append(_Group(group, options[group.id]))
    return out


def _pick_variant(
    item: MenuItem, variant_id: uuid.UUID | None, variants: list[ItemVariant]
) -> ItemVariant | None:
    active = [v for v in variants if v.active]
    if not active:
        if variant_id:
            raise Unprocessable(f"{item.name} has no such size")
        return None
    if variant_id is None:
        defaults = [v for v in active if v.is_default]
        if len(active) == 1 or defaults:
            return (defaults or active)[0]
        raise Unprocessable(f"Choose a size for {item.name}")
    for v in active:
        if v.id == variant_id:
            return v
    raise Unprocessable(f"{item.name} has no such size")


def _pick_modifiers(
    item: MenuItem, option_ids: list[uuid.UUID], groups: list[_Group]
) -> tuple[list[dict[str, object]], int]:
    chosen = set(option_ids)
    known = {oid for g in groups for oid in g.options}
    if chosen - known:
        raise Unprocessable(f"Some choices are not available for {item.name}")
    snapshot: list[dict[str, object]] = []
    total = 0
    for g in groups:
        picked = [g.options[oid] for oid in g.options if oid in chosen]
        low, high = g.group.min_select, g.group.max_select
        if len(picked) < low or len(picked) > high:
            raise Unprocessable(
                f"Pick between {low} and {high} for {g.group.name} on {item.name}"
                if low
                else f"Pick at most {high} for {g.group.name} on {item.name}"
            )
        for o in picked:
            snapshot.append({"group": g.group.name, "name": o.name, "price": o.price_delta})
            total += o.price_delta
    return snapshot, total


# ---- placing -----------------------------------------------------------------------------------


async def check_table_rate(
    session: AsyncSession, outlet_id: uuid.UUID, table_id: uuid.UUID
) -> None:
    limit = int(await flags.get_setting(session, outlet_id, "orders.max_per_table_window"))
    window = int(await flags.get_setting(session, outlet_id, "orders.window_minutes"))
    count = await session.scalar(
        select(func.count())
        .select_from(Order)
        .where(
            Order.outlet_id == outlet_id,
            Order.table_id == table_id,
            Order.created_at > utcnow() - timedelta(minutes=window),
        )
    )
    if (count or 0) >= limit:
        raise TooManyRequests(
            "This table has placed many orders in a short time. Please call a waiter."
        )


async def place_order(
    session: AsyncSession,
    outlet_id: uuid.UUID,
    sitting: SeatingSession,
    data: s.GuestOrderIn,
    *,
    placed_by: str,
    staff_id: uuid.UUID | None = None,
) -> Order:
    if sitting.status != "open":
        raise Conflict("This table's session has ended")
    await hooks.fire("order.placing", session, session_row=sitting)
    items = await build_items(session, outlet_id, data.items, "dine_in")
    accept_now = placed_by == "staff" or bool(
        await flags.get_setting(session, outlet_id, "auto_accept_orders")
    )
    order = Order(
        outlet_id=outlet_id,
        number=await next_number(session, outlet_id, "order"),
        session_id=sitting.id,
        table_id=sitting.table_id,
        placed_by=placed_by,
        staff_id=staff_id,
        customer_id=sitting.customer_id,
        note=data.note,
    )
    session.add(order)
    await session.flush()
    for item in items:
        item.order_id = order.id
    session.add_all(items)
    await session.flush()
    add_event(session, order, "order.placed", placed_by, {"items": len(items)})
    await hooks.fire("order.placed", session, order=order, items=items)
    await emit(
        session,
        outlet_id,
        channel(outlet_id, "orders"),
        "order.placed",
        {"order_id": str(order.id), "number": order.number, "table_id": str(order.table_id)},
    )
    if accept_now:
        await accept_items(session, order, items, actor=placed_by)
    else:
        await notify_guest(session, order, "order.updated")
    return order


def add_event(
    session: AsyncSession,
    order: Order,
    type_: str,
    actor: str,
    data: dict[str, object] | None = None,
    item_id: uuid.UUID | None = None,
) -> None:
    session.add(
        OrderEvent(
            outlet_id=order.outlet_id,
            order_id=order.id,
            item_id=item_id,
            type=type_,
            actor=actor,
            data=data or {},
        )
    )


async def notify_guest(session: AsyncSession, order: Order, type_: str) -> None:
    room = guest_channel(order.session_id)
    if room:
        await emit(
            session,
            order.outlet_id,
            room,
            type_,
            {"order_id": str(order.id), "status": order.status},
        )


# ---- lifecycle ---------------------------------------------------------------------------------


def derive_status(statuses: list[str]) -> str:
    live = [x for x in statuses if x != "cancelled"]
    if not live:
        return "cancelled"
    return min(live, key=ORDER_FLOW.index)


async def load_items(session: AsyncSession, order_id: uuid.UUID) -> list[OrderItem]:
    rows = await session.scalars(
        select(OrderItem)
        .where(OrderItem.order_id == order_id)
        .order_by(OrderItem.created_at, OrderItem.id)
    )
    return list(rows)


async def refresh_order(session: AsyncSession, order: Order) -> None:
    """Recompute the order status from its items and tell listeners."""
    if order.status in {"billed", "paid"}:
        return
    items = await load_items(session, order.id)
    new = derive_status([i.status for i in items])
    changed = new != order.status
    order.status = new
    await emit(
        session,
        order.outlet_id,
        channel(order.outlet_id, "orders"),
        "order.updated",
        {"order_id": str(order.id), "status": new, "table_id": str(order.table_id)},
    )
    if changed:
        await notify_guest(session, order, "order.updated")


async def accept_items(
    session: AsyncSession, order: Order, items: list[OrderItem], *, actor: str
) -> list[OrderItem]:
    pending = [i for i in items if i.status == "placed"]
    if not pending:
        raise Conflict("Nothing to accept on this order")
    for item in pending:
        _advance(item, "accepted")
        add_event(session, order, "item.accepted", actor, item_id=item.id)
    await refresh_order(session, order)
    await emit(
        session,
        order.outlet_id,
        channel(order.outlet_id, "kitchen"),
        "ticket.new",
        {"order_id": str(order.id), "item_ids": [str(i.id) for i in pending]},
    )
    await hooks.fire("order.accepted", session, order=order, items=pending)
    return pending


def _advance(item: OrderItem, status: str) -> None:
    item.status = status
    setattr(item, STAMP[status], utcnow())


async def set_item_status(
    session: AsyncSession, order: Order, item: OrderItem, status: str, *, actor: str
) -> None:
    if order.status in FROZEN_ORDER:
        raise Conflict("This order is closed")
    if status == "accepted":
        await accept_items(session, order, [item], actor=actor)
        return
    if NEXT_STATUS.get(item.status) != status:
        raise Conflict(f"A {item.status} item cannot move to {status}")
    _advance(item, status)
    add_event(session, order, f"item.{status}", actor, item_id=item.id)
    await refresh_order(session, order)
    await emit(
        session,
        order.outlet_id,
        channel(order.outlet_id, "kitchen"),
        "ticket.updated",
        {"order_id": str(order.id), "item_id": str(item.id), "status": status},
    )
    await hooks.fire(f"order_item.{status}", session, order=order, item=item)


async def cancel_item(
    session: AsyncSession, order: Order, item: OrderItem, reason: str, *, actor: str
) -> None:
    if order.status in FROZEN_ORDER:
        raise Conflict("This order is closed. Use a bill adjustment instead.")
    if item.status not in CANCELLABLE:
        raise Conflict("This item can no longer be cancelled")
    was = item.status
    item.status = "cancelled"
    item.cancel_reason = reason
    item.cancelled_at = utcnow()
    add_event(session, order, "item.cancelled", actor, {"reason": reason, "was": was}, item.id)
    await refresh_order(session, order)
    await emit(
        session,
        order.outlet_id,
        channel(order.outlet_id, "kitchen"),
        "ticket.cancelled",
        {"order_id": str(order.id), "item_id": str(item.id)},
    )
    await hooks.fire("order_item.cancelled", session, order=order, item=item, was=was)


async def get_order(session: AsyncSession, outlet_id: uuid.UUID, order_id: uuid.UUID) -> Order:
    order = await session.get(Order, order_id)
    if order is None or order.outlet_id != outlet_id:
        raise NotFound("Order not found")
    return order


async def get_item(
    session: AsyncSession, outlet_id: uuid.UUID, item_id: uuid.UUID
) -> tuple[Order, OrderItem]:
    item = await session.get(OrderItem, item_id)
    if item is None or item.outlet_id != outlet_id:
        raise NotFound("Order item not found")
    return await get_order(session, outlet_id, item.order_id), item


# ---- output ------------------------------------------------------------------------------------


async def orders_out(session: AsyncSession, orders: list[Order]) -> list[s.OrderOut]:
    if not orders:
        return []
    items: dict[uuid.UUID, list[OrderItem]] = defaultdict(list)
    for row in await session.scalars(
        select(OrderItem)
        .where(OrderItem.order_id.in_([o.id for o in orders]))
        .order_by(OrderItem.created_at, OrderItem.id)
    ):
        items[row.order_id].append(row)
    table_ids = {o.table_id for o in orders if o.table_id}
    numbers: dict[uuid.UUID, int] = {}
    if table_ids:
        numbers = dict(
            (await session.execute(select(Table.id, Table.number).where(Table.id.in_(table_ids))))
            .tuples()
            .all()
        )
    out = []
    for o in orders:
        rows = items[o.id]
        out.append(
            s.OrderOut(
                id=o.id,
                number=o.number,
                session_id=o.session_id,
                table_id=o.table_id,
                table_number=numbers.get(o.table_id) if o.table_id else None,
                channel=o.channel,
                status=o.status,
                placed_by=o.placed_by,
                note=o.note,
                created_at=o.created_at,
                subtotal=sum(i.line_total for i in rows if i.status != "cancelled"),
                items=[s.OrderItemOut.model_validate(i) for i in rows],
            )
        )
    return out


# ---- guest requests and feedback ---------------------------------------------------------------


async def raise_request(
    session: AsyncSession, outlet_id: uuid.UUID, sitting: SeatingSession, data: s.RequestIn
) -> GuestRequest:
    """One open request per kind per table; a repeat returns the open one."""
    existing = await session.scalar(
        select(GuestRequest).where(
            GuestRequest.session_id == sitting.id,
            GuestRequest.kind == data.kind,
            GuestRequest.status == "open",
        )
    )
    if existing:
        return existing
    cooldown = int(await flags.get_setting(session, outlet_id, "requests.cooldown_seconds"))
    last = await session.scalar(
        select(func.max(GuestRequest.created_at)).where(
            GuestRequest.session_id == sitting.id, GuestRequest.kind == data.kind
        )
    )
    if last and last > utcnow() - timedelta(seconds=cooldown):
        raise TooManyRequests("We have just attended to this. Please wait a moment.")
    row = GuestRequest(
        outlet_id=outlet_id,
        session_id=sitting.id,
        table_id=sitting.table_id,
        kind=data.kind,
        note=data.note,
    )
    session.add(row)
    if data.kind == "bill":
        sitting.bill_requested_at = utcnow()
    await session.flush()
    await emit(
        session,
        outlet_id,
        channel(outlet_id, "requests"),
        "request.created",
        {"id": str(row.id), "kind": row.kind, "table_id": str(row.table_id)},
    )
    await hooks.fire("guest_request.created", session, request=row)
    return row


async def resolve_request(session: AsyncSession, row: GuestRequest, staff_id: uuid.UUID) -> None:
    if row.status != "open":
        raise Conflict("Already resolved")
    row.status = "done"
    row.resolved_at = utcnow()
    row.resolved_by = staff_id
    await emit(
        session,
        row.outlet_id,
        channel(row.outlet_id, "requests"),
        "request.resolved",
        {"id": str(row.id)},
    )
    room = guest_channel(row.session_id)
    if room:
        await emit(
            session, row.outlet_id, room, "request.resolved", {"id": str(row.id), "kind": row.kind}
        )


async def leave_feedback(
    session: AsyncSession, outlet_id: uuid.UUID, sitting: SeatingSession, data: s.FeedbackIn
) -> Feedback:
    if await session.scalar(select(Feedback.id).where(Feedback.session_id == sitting.id)):
        raise Conflict("Thank you, feedback was already received for this visit")
    row = Feedback(
        outlet_id=outlet_id,
        session_id=sitting.id,
        waiter_id=sitting.waiter_id,
        rating=data.rating,
        comment=data.comment,
    )
    session.add(row)
    await session.flush()
    await emit(
        session,
        outlet_id,
        channel(outlet_id, "alerts"),
        "feedback.received",
        {"id": str(row.id), "rating": row.rating},
    )
    await hooks.fire("feedback.received", session, feedback=row)
    return row


async def release_billed_orders(session: AsyncSession, session_id: uuid.UUID) -> None:
    """After a bill is voided its orders go back to their kitchen status."""
    rows = await session.scalars(
        select(Order).where(Order.session_id == session_id, Order.status.in_(["billed", "paid"]))
    )
    for order in rows:
        order.status = derive_status([i.status for i in await load_items(session, order.id)])
        await emit(
            session,
            order.outlet_id,
            channel(order.outlet_id, "orders"),
            "order.updated",
            {"order_id": str(order.id), "status": order.status, "table_id": str(order.table_id)},
        )


async def set_session_orders_status(
    session: AsyncSession, session_id: uuid.UUID, status: str
) -> None:
    """Mark every live order of a session as billed or paid."""
    rows = await session.scalars(
        select(Order).where(Order.session_id == session_id, Order.status != "cancelled")
    )
    for order in rows:
        order.status = status
        add_event(session, order, f"order.{status}", "billing")
