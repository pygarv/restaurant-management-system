"""Order, request and feedback API for staff."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from app.core.auth import Staff, require
from app.core.crud import get_scoped
from app.core.errors import Forbidden, NotFound, Unprocessable
from app.core.principals import StaffPrincipal
from app.db import SessionDep
from app.floor import service as floor
from app.floor.models import SeatingSession, Table
from app.orders import schemas as s
from app.orders import service
from app.orders.models import Feedback, GuestRequest, Order

router = APIRouter(tags=["orders"])

Reader = Annotated[StaffPrincipal, Depends(require("orders.read"))]
Writer = Annotated[StaffPrincipal, Depends(require("orders.write"))]
Canceller = Annotated[StaffPrincipal, Depends(require("orders.cancel"))]
Reporter = Annotated[StaffPrincipal, Depends(require("reports.read"))]

KITCHEN_STATUSES = {"preparing", "ready"}


def actor(p: StaffPrincipal) -> str:
    return f"staff:{p.user_id}"


@router.post("/orders", status_code=201)
async def place_staff_order(data: s.StaffOrderIn, session: SessionDep, p: Writer) -> s.OrderOut:
    """Take an order for a table. Seats the table first if nobody is sitting there."""
    sitting = await _target_session(session, p, data)
    order = await service.place_order(
        session, p.outlet_id, sitting, data, placed_by="staff", staff_id=p.user_id
    )
    return (await service.orders_out(session, [order]))[0]


async def _target_session(
    session: SessionDep, p: StaffPrincipal, data: s.StaffOrderIn
) -> SeatingSession:
    if data.session_id:
        return await floor.get_open_session(session, p.outlet_id, data.session_id)
    if data.table_id is None:
        raise Unprocessable("Give a table or a session")
    table = await get_scoped(session, Table, data.table_id, p.outlet_id, "Table")
    busy = await floor.open_session_ids_for_tables(session, p.outlet_id, [table.id])
    if table.id in busy:
        sitting = await floor.get_open_session(session, p.outlet_id, busy[table.id])
        if sitting.waiter_id is None and p.can("floor.write"):
            sitting.waiter_id = p.user_id  # the first waiter to serve a QR table owns it
        return sitting
    if not p.can("floor.write"):
        raise Forbidden("You cannot seat guests")
    return await floor.seat(session, p.outlet_id, table, waiter_id=p.user_id)


@router.get("/orders")
async def list_orders(
    session: SessionDep,
    p: Reader,
    status: str | None = None,
    session_id: uuid.UUID | None = None,
    active: bool = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[s.OrderOut]:
    q = select(Order).where(Order.outlet_id == p.outlet_id)
    if status:
        q = q.where(Order.status == status)
    if session_id:
        q = q.where(Order.session_id == session_id)
    if active:
        q = q.where(Order.status.in_(["placed", "accepted", "preparing", "ready", "served"]))
    rows = await session.scalars(q.order_by(Order.created_at.desc()).limit(limit))
    return await service.orders_out(session, list(rows))


@router.get("/orders/{order_id}")
async def get_order(order_id: uuid.UUID, session: SessionDep, p: Reader) -> s.OrderOut:
    order = await service.get_order(session, p.outlet_id, order_id)
    return (await service.orders_out(session, [order]))[0]


@router.post("/orders/{order_id}/accept")
async def accept_order(order_id: uuid.UUID, session: SessionDep, p: Writer) -> s.OrderOut:
    order = await service.get_order(session, p.outlet_id, order_id)
    items = await service.load_items(session, order.id)
    await service.accept_items(session, order, items, actor=actor(p))
    return (await service.orders_out(session, [order]))[0]


@router.post("/orders/{order_id}/cancel")
async def cancel_order(
    order_id: uuid.UUID, data: s.CancelIn, session: SessionDep, p: Canceller
) -> s.OrderOut:
    order = await service.get_order(session, p.outlet_id, order_id)
    for item in await service.load_items(session, order.id):
        if item.status in service.CANCELLABLE:
            await service.cancel_item(session, order, item, data.reason, actor=actor(p))
    return (await service.orders_out(session, [order]))[0]


@router.post("/order-items/{item_id}/status")
async def set_item_status(
    item_id: uuid.UUID, data: s.ItemStatusIn, session: SessionDep, p: Staff
) -> s.OrderOut:
    needed = "kitchen.write" if data.status in KITCHEN_STATUSES else "orders.write"
    if not p.can(needed):
        raise Forbidden(f"Missing permission: {needed}")
    order, item = await service.get_item(session, p.outlet_id, item_id)
    await service.set_item_status(session, order, item, data.status, actor=actor(p))
    return (await service.orders_out(session, [order]))[0]


@router.post("/order-items/{item_id}/cancel")
async def cancel_item(
    item_id: uuid.UUID, data: s.CancelIn, session: SessionDep, p: Canceller
) -> s.OrderOut:
    order, item = await service.get_item(session, p.outlet_id, item_id)
    await service.cancel_item(session, order, item, data.reason, actor=actor(p))
    return (await service.orders_out(session, [order]))[0]


# ---- requests ----------------------------------------------------------------------------------


@router.get("/requests")
async def list_requests(
    session: SessionDep, p: Reader, status: str = "open"
) -> list[s.StaffRequestOut]:
    rows = (
        await session.scalars(
            select(GuestRequest)
            .where(GuestRequest.outlet_id == p.outlet_id, GuestRequest.status == status)
            .order_by(GuestRequest.created_at)
        )
    ).all()
    numbers = dict(
        (
            await session.execute(
                select(Table.id, Table.number).where(Table.outlet_id == p.outlet_id)
            )
        )
        .tuples()
        .all()
    )
    out = []
    for r in rows:
        item = s.StaffRequestOut.model_validate(r)
        item.table_number = numbers.get(r.table_id)
        out.append(item)
    return out


@router.post("/requests/{request_id}/resolve")
async def resolve_request(request_id: uuid.UUID, session: SessionDep, p: Writer) -> s.RequestOut:
    row = await session.get(GuestRequest, request_id)
    if row is None or row.outlet_id != p.outlet_id:
        raise NotFound("Request not found")
    await service.resolve_request(session, row, p.user_id)
    return s.RequestOut.model_validate(row)


@router.get("/feedback")
async def list_feedback(
    session: SessionDep, p: Reporter, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[s.FeedbackOut]:
    rows = await session.scalars(
        select(Feedback)
        .where(Feedback.outlet_id == p.outlet_id)
        .order_by(Feedback.created_at.desc())
        .limit(limit)
    )
    return [s.FeedbackOut.model_validate(r) for r in rows]
