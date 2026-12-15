"""Guest API: join a table from its QR code, read the menu, request a booking."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.catalog import service as catalog
from app.catalog.schemas import MenuCategoryOut
from app.core.auth import Guest, issue_guest_token
from app.core.errors import Conflict, NotFound
from app.core.models import Outlet
from app.core.principals import GuestPrincipal
from app.core.ratelimit import limit
from app.db import SessionDep
from app.floor import schemas as s
from app.floor import service
from app.floor.models import SeatingSession, Table
from app.orders import schemas as o
from app.orders import service as orders
from app.orders.models import GuestRequest, Order

router = APIRouter(prefix="/guest", tags=["guest"])

JoinLimit = Depends(limit("guest-join", 30, 60))
BookingLimit = Depends(limit("guest-booking", 5, 600))


@router.post("/session", dependencies=[JoinLimit])
async def join_table(data: s.GuestSessionIn, session: SessionDep) -> s.GuestSessionOut:
    """Scan a table QR. Guests at the same table share one session."""
    table = await session.scalar(
        select(Table).where(Table.qr_token == data.qr_token, Table.active.is_(True))
    )
    outlet = await session.get(Outlet, table.outlet_id) if table else None
    if table is None or outlet is None or not outlet.active:
        raise NotFound("This QR code is not valid")
    busy = await service.open_session_ids_for_tables(session, outlet.id, [table.id])
    sitting = await session.get(SeatingSession, busy[table.id]) if table.id in busy else None
    if sitting is None:
        sitting = await service.seat(session, outlet.id, table, source="qr")
    token = issue_guest_token(outlet.id, table.id, sitting.id, sitting.customer_id)
    return s.GuestSessionOut(
        token=token,
        session_id=sitting.id,
        outlet=s.GuestOutletOut(code=outlet.code, name=outlet.name),
        table=s.GuestTableOut(id=table.id, number=table.number, label=table.label),
    )


@router.get("/menu")
async def menu(session: SessionDep, g: Guest) -> list[MenuCategoryOut]:
    return await catalog.menu_tree(session, g.outlet_id)


@router.post("/reservations", status_code=201, dependencies=[BookingLimit])
async def request_reservation(
    data: s.GuestReservationIn, session: SessionDep
) -> s.GuestReservationOut:
    outlet = await session.scalar(
        select(Outlet).where(Outlet.code == data.outlet_code.upper(), Outlet.active.is_(True))
    )
    if outlet is None:
        raise NotFound("Restaurant not found")
    row = await service.create_reservation(session, outlet.id, data, source="guest")
    return s.GuestReservationOut(id=row.id, status=row.status, starts_at=row.starts_at)


async def _sitting(session: SessionDep, g: GuestPrincipal) -> SeatingSession:
    row = await session.get(SeatingSession, g.session_id)
    if row is None or row.outlet_id != g.outlet_id:
        raise NotFound("Session not found")
    return row


@router.post("/orders", status_code=201)
async def place_order(data: o.GuestOrderIn, session: SessionDep, g: Guest) -> o.OrderOut:
    sitting = await _sitting(session, g)
    await orders.check_table_rate(session, g.outlet_id, sitting.table_id)
    order = await orders.place_order(session, g.outlet_id, sitting, data, placed_by="guest")
    return (await orders.orders_out(session, [order]))[0]


@router.get("/orders")
async def my_orders(session: SessionDep, g: Guest) -> list[o.OrderOut]:
    rows = await session.scalars(
        select(Order).where(Order.session_id == g.session_id).order_by(Order.created_at)
    )
    return await orders.orders_out(session, list(rows))


@router.post("/order-items/{item_id}/cancel")
async def cancel_my_item(item_id: uuid.UUID, session: SessionDep, g: Guest) -> o.OrderOut:
    """Guests may withdraw a dish until the waiter has accepted it."""
    order, item = await orders.get_item(session, g.outlet_id, item_id)
    if order.session_id != g.session_id:
        raise NotFound("Order item not found")
    if item.status != "placed":
        raise Conflict("The kitchen has already started on this. Please ask your waiter.")
    await orders.cancel_item(session, order, item, "Cancelled by guest", actor="guest")
    return (await orders.orders_out(session, [order]))[0]


@router.post("/requests")
async def ask_for_help(data: o.RequestIn, session: SessionDep, g: Guest) -> o.RequestOut:
    sitting = await _sitting(session, g)
    row = await orders.raise_request(session, g.outlet_id, sitting, data)
    return o.RequestOut.model_validate(row)


@router.get("/requests")
async def my_requests(session: SessionDep, g: Guest) -> list[o.RequestOut]:
    rows = await session.scalars(
        select(GuestRequest)
        .where(GuestRequest.session_id == g.session_id, GuestRequest.status == "open")
        .order_by(GuestRequest.created_at)
    )
    return [o.RequestOut.model_validate(r) for r in rows]


@router.post("/feedback", status_code=201)
async def leave_feedback(data: o.FeedbackIn, session: SessionDep, g: Guest) -> o.FeedbackOut:
    sitting = await _sitting(session, g)
    row = await orders.leave_feedback(session, g.outlet_id, sitting, data)
    return o.FeedbackOut.model_validate(row)
