"""Kitchen board and prep timing."""

from __future__ import annotations

import uuid
from collections import defaultdict

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.models import Station
from app.core import flags
from app.core.errors import Conflict
from app.core.models import Outlet
from app.core.timeutil import business_date, business_day_bounds
from app.db import utcnow
from app.floor.models import Table
from app.kitchen import schemas as s
from app.orders import service as orders
from app.orders.models import Order, OrderItem
from app.orders.schemas import OrderItemOut

OPEN = ("accepted", "preparing", "ready")


async def board(
    session: AsyncSession, outlet_id: uuid.UUID, station_id: uuid.UUID | None
) -> s.Board:
    target = int(await flags.get_setting(session, outlet_id, "prep_target_minutes"))
    # Items of billed, paid or cancelled orders can no longer move, so they stay off the board.
    q = (
        select(OrderItem)
        .join(Order, Order.id == OrderItem.order_id)
        .where(
            OrderItem.outlet_id == outlet_id,
            OrderItem.status.in_(OPEN),
            Order.status.not_in(orders.FROZEN_ORDER),
        )
    )
    if station_id:
        q = q.where(OrderItem.station_id == station_id)
    rows = (await session.scalars(q.order_by(OrderItem.accepted_at, OrderItem.id))).all()
    if not rows:
        return s.Board(target_minutes=target, tickets=[])
    order_ids = {r.order_id for r in rows}
    ordered = {o.id: o for o in await session.scalars(select(Order).where(Order.id.in_(order_ids)))}
    numbers = dict(
        (await session.execute(select(Table.id, Table.number).where(Table.outlet_id == outlet_id)))
        .tuples()
        .all()
    )
    names = dict(
        (
            await session.execute(
                select(Station.id, Station.name).where(Station.outlet_id == outlet_id)
            )
        )
        .tuples()
        .all()
    )
    grouped: dict[uuid.UUID, list[OrderItem]] = defaultdict(list)
    for r in rows:
        grouped[r.order_id].append(r)
    now = utcnow()
    tickets = []
    for oid, items in grouped.items():
        order = ordered[oid]
        started = min(i.accepted_at or i.created_at for i in items)
        age = int((now - started).total_seconds() // 60)
        waiting = [i for i in items if i.status != "ready"]
        tickets.append(
            s.Ticket(
                order_id=oid,
                number=order.number,
                table_number=numbers.get(order.table_id) if order.table_id else None,
                note=order.note,
                accepted_at=started,
                age_minutes=age,
                overdue=bool(waiting) and age >= target,
                items=[
                    s.TicketItem(
                        **OrderItemOut.model_validate(i).model_dump(),
                        station_name=names.get(i.station_id) if i.station_id else None,
                    )
                    for i in items
                ],
            )
        )
    tickets.sort(key=lambda t: t.accepted_at)
    return s.Board(target_minutes=target, tickets=tickets)


async def advance_ticket(
    session: AsyncSession,
    outlet_id: uuid.UUID,
    order: Order,
    to: str,
    station_id: uuid.UUID | None,
    actor: str,
) -> None:
    """Move every item that is one step behind `to`, optionally only for one station."""
    previous = {"preparing": "accepted", "ready": "preparing"}[to]
    moved = 0
    for item in await orders.load_items(session, order.id):
        if item.status == previous and (station_id is None or item.station_id == station_id):
            await orders.set_item_status(session, order, item, to, actor=actor)
            moved += 1
    if not moved:
        raise Conflict(f"No {previous} items to move to {to}")


async def stats(session: AsyncSession, outlet_id: uuid.UUID) -> list[s.StationStat]:
    outlet = await session.get(Outlet, outlet_id)
    tz = outlet.timezone if outlet else "Asia/Kolkata"
    start, end = business_day_bounds(tz, business_date(tz))
    seconds = func.avg(func.extract("epoch", OrderItem.ready_at - OrderItem.accepted_at))
    result = await session.execute(
        select(OrderItem.station_id, func.count(), seconds)
        .where(
            OrderItem.outlet_id == outlet_id,
            OrderItem.ready_at >= start,
            OrderItem.ready_at < end,
            OrderItem.accepted_at.is_not(None),
        )
        .group_by(OrderItem.station_id)
    )
    names = dict(
        (
            await session.execute(
                select(Station.id, Station.name).where(Station.outlet_id == outlet_id)
            )
        )
        .tuples()
        .all()
    )
    return [
        s.StationStat(
            station_id=sid,
            station_name=names.get(sid) if sid else None,
            items_done=count,
            avg_prep_minutes=round(float(avg) / 60, 1) if avg is not None else None,
        )
        for sid, count, avg in result.all()
    ]
