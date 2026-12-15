"""Floor and reservation API for staff."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from app.core.audit import audit
from app.core.auth import require
from app.core.crud import apply_patch, get_scoped
from app.core.errors import Conflict
from app.core.models import Outlet
from app.core.principals import StaffPrincipal
from app.core.realtime import emit
from app.core.timeutil import business_day_bounds
from app.db import SessionDep
from app.floor import schemas as s
from app.floor import service
from app.floor.models import Reservation, SeatingSession, Section, Table

router = APIRouter(tags=["floor"])

FloorReader = Annotated[StaffPrincipal, Depends(require("floor.read"))]
FloorWriter = Annotated[StaffPrincipal, Depends(require("floor.write"))]
FloorManager = Annotated[StaffPrincipal, Depends(require("floor.manage"))]
BookingReader = Annotated[StaffPrincipal, Depends(require("reservations.read"))]
BookingWriter = Annotated[StaffPrincipal, Depends(require("reservations.write"))]


# ---- sections ----------------------------------------------------------------------------------


@router.get("/sections")
async def list_sections(session: SessionDep, p: FloorReader) -> list[s.SectionOut]:
    rows = await session.scalars(
        select(Section)
        .where(Section.outlet_id == p.outlet_id)
        .order_by(Section.sort_order, Section.name)
    )
    return [s.SectionOut.model_validate(r) for r in rows]


@router.post("/sections", status_code=201)
async def create_section(data: s.SectionIn, session: SessionDep, p: FloorManager) -> s.SectionOut:
    row = Section(outlet_id=p.outlet_id, **data.model_dump())
    session.add(row)
    await session.flush()
    return s.SectionOut.model_validate(row)


@router.patch("/sections/{section_id}")
async def update_section(
    section_id: uuid.UUID, data: s.SectionPatch, session: SessionDep, p: FloorManager
) -> s.SectionOut:
    row = await get_scoped(session, Section, section_id, p.outlet_id, "Section")
    apply_patch(row, data.model_dump(exclude_unset=True))
    return s.SectionOut.model_validate(row)


# ---- tables ------------------------------------------------------------------------------------


@router.get("/tables")
async def list_tables(session: SessionDep, p: FloorReader) -> list[s.TableOut]:
    rows = await session.scalars(
        select(Table).where(Table.outlet_id == p.outlet_id).order_by(Table.number)
    )
    return [s.TableOut.model_validate(r) for r in rows]


@router.post("/tables", status_code=201)
async def create_table(data: s.TableIn, session: SessionDep, p: FloorManager) -> s.TableOut:
    await service.check_section(session, p.outlet_id, data.section_id)
    if await service.number_taken(session, p.outlet_id, data.number):
        raise Conflict(f"Table {data.number} already exists")
    row = Table(outlet_id=p.outlet_id, qr_token=service.new_qr_token(), **data.model_dump())
    session.add(row)
    await session.flush()
    return s.TableOut.model_validate(row)


@router.post("/tables/bulk", status_code=201)
async def create_tables(
    data: s.TableBulkIn, session: SessionDep, p: FloorManager
) -> list[s.TableOut]:
    rows = await service.create_tables(
        session, p.outlet_id, data.count, data.seats, data.section_id, data.start_number
    )
    return [s.TableOut.model_validate(r) for r in rows]


@router.patch("/tables/{table_id}")
async def update_table(
    table_id: uuid.UUID, data: s.TablePatch, session: SessionDep, p: FloorManager
) -> s.TableOut:
    row = await get_scoped(session, Table, table_id, p.outlet_id, "Table")
    changes = data.model_dump(exclude_unset=True)
    if "section_id" in changes:
        await service.check_section(session, p.outlet_id, changes["section_id"])
    if changes.get("number") and await service.number_taken(
        session, p.outlet_id, changes["number"], row.id
    ):
        raise Conflict(f"Table {changes['number']} already exists")
    apply_patch(row, changes)
    return s.TableOut.model_validate(row)


@router.post("/tables/{table_id}/rotate-qr")
async def rotate_qr(table_id: uuid.UUID, session: SessionDep, p: FloorManager) -> s.TableOut:
    """Issue a new QR token. The printed code on the old one stops working."""
    row = await get_scoped(session, Table, table_id, p.outlet_id, "Table")
    row.qr_token = service.new_qr_token()
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="table.rotate_qr",
        entity="table",
        entity_id=row.id,
    )
    return s.TableOut.model_validate(row)


@router.post("/tables/{table_id}/clean")
async def mark_clean(table_id: uuid.UUID, session: SessionDep, p: FloorWriter) -> s.TableOut:
    row = await get_scoped(session, Table, table_id, p.outlet_id, "Table")
    row.needs_cleaning = False
    await emit(
        session,
        p.outlet_id,
        service.floor_channel(p.outlet_id),
        "table.cleaned",
        {"table_id": str(row.id)},
    )
    return s.TableOut.model_validate(row)


@router.get("/floor")
async def floor(session: SessionDep, p: FloorReader) -> s.FloorOut:
    return await service.floor_view(session, p.outlet_id)


# ---- seating sessions --------------------------------------------------------------------------


@router.post("/tables/{table_id}/seat", status_code=201)
async def seat_table(
    table_id: uuid.UUID, data: s.SeatIn, session: SessionDep, p: FloorWriter
) -> s.SessionOut:
    table = await get_scoped(session, Table, table_id, p.outlet_id, "Table")
    row = await service.seat(
        session, p.outlet_id, table, guests=data.guests, waiter_id=data.waiter_id or p.user_id
    )
    return await service.session_out(session, row)


@router.get("/sessions/{session_id}")
async def get_session(session_id: uuid.UUID, session: SessionDep, p: FloorReader) -> s.SessionOut:
    row = await get_scoped(session, SeatingSession, session_id, p.outlet_id, "Session")
    return await service.session_out(session, row)


@router.patch("/sessions/{session_id}")
async def update_session(
    session_id: uuid.UUID, data: s.SessionPatch, session: SessionDep, p: FloorWriter
) -> s.SessionOut:
    row = await service.get_open_session(session, p.outlet_id, session_id)
    changes = data.model_dump(exclude_unset=True)
    if changes.get("waiter_id"):
        await service.check_waiter(session, p.outlet_id, changes["waiter_id"])
    apply_patch(row, changes)
    await emit(
        session,
        p.outlet_id,
        service.floor_channel(p.outlet_id),
        "session.updated",
        {"session_id": str(row.id)},
    )
    return await service.session_out(session, row)


@router.post("/sessions/{session_id}/move")
async def move_session(
    session_id: uuid.UUID, data: s.MoveIn, session: SessionDep, p: FloorWriter
) -> s.SessionOut:
    row = await service.get_open_session(session, p.outlet_id, session_id)
    target = await get_scoped(session, Table, data.table_id, p.outlet_id, "Table")
    await service.move_session(session, p.outlet_id, row, target)
    return await service.session_out(session, row)


@router.post("/sessions/{session_id}/merge")
async def merge_session(
    session_id: uuid.UUID, data: s.MergeIn, session: SessionDep, p: FloorWriter
) -> s.SessionOut:
    row = await service.get_open_session(session, p.outlet_id, session_id)
    tables = [await get_scoped(session, Table, tid, p.outlet_id, "Table") for tid in data.table_ids]
    await service.merge_tables(session, p.outlet_id, row, tables)
    return await service.session_out(session, row)


@router.post("/sessions/{session_id}/close")
async def close_session(session_id: uuid.UUID, session: SessionDep, p: FloorWriter) -> s.SessionOut:
    row = await service.get_open_session(session, p.outlet_id, session_id)
    await service.close_session(session, p.outlet_id, row)
    return await service.session_out(session, row)


# ---- reservations ------------------------------------------------------------------------------


@router.get("/reservations")
async def list_reservations(
    session: SessionDep,
    p: BookingReader,
    day: Annotated[date | None, Query()] = None,
    status: str | None = None,
) -> list[s.ReservationOut]:
    q = select(Reservation).where(Reservation.outlet_id == p.outlet_id)
    if day:
        tz = await service_timezone(session, p)
        start, end = business_day_bounds(tz, day)
        q = q.where(Reservation.starts_at >= start, Reservation.starts_at < end)
    if status:
        q = q.where(Reservation.status == status)
    rows = await session.scalars(q.order_by(Reservation.starts_at))
    full = p.can("customers.view_phone")
    return [service.reservation_out(r, full_phone=full) for r in rows]


async def service_timezone(session: SessionDep, p: StaffPrincipal) -> str:
    outlet = await session.get(Outlet, p.outlet_id)
    return outlet.timezone if outlet else "Asia/Kolkata"


@router.get("/reservations/availability")
async def availability(
    session: SessionDep,
    p: BookingReader,
    starts_at: Annotated[datetime, Query()],
    guests: Annotated[int, Query(ge=1, le=100)],
    duration_minutes: Annotated[int, Query(ge=15, le=480)] = 90,
) -> list[s.TableOut]:
    tables = await service.free_tables(session, p.outlet_id, starts_at, duration_minutes, guests)
    return [s.TableOut.model_validate(t) for t in tables]


@router.post("/reservations", status_code=201)
async def create_reservation(
    data: s.ReservationIn, session: SessionDep, p: BookingWriter
) -> s.ReservationOut:
    row = await service.create_reservation(
        session, p.outlet_id, data, source="staff", created_by=p.user_id
    )
    return service.reservation_out(row, full_phone=p.can("customers.view_phone"))


@router.patch("/reservations/{reservation_id}")
async def update_reservation(
    reservation_id: uuid.UUID, data: s.ReservationPatch, session: SessionDep, p: BookingWriter
) -> s.ReservationOut:
    row = await get_scoped(session, Reservation, reservation_id, p.outlet_id, "Reservation")
    await service.update_reservation(session, p.outlet_id, row, data)
    return service.reservation_out(row, full_phone=p.can("customers.view_phone"))


@router.post("/reservations/{reservation_id}/confirm")
async def confirm(
    reservation_id: uuid.UUID, data: s.ConfirmIn, session: SessionDep, p: BookingWriter
) -> s.ReservationOut:
    row = await get_scoped(session, Reservation, reservation_id, p.outlet_id, "Reservation")
    await service.confirm_reservation(session, p.outlet_id, row, data.table_id)
    return service.reservation_out(row, full_phone=p.can("customers.view_phone"))


@router.post("/reservations/{reservation_id}/cancel")
async def cancel(
    reservation_id: uuid.UUID, session: SessionDep, p: BookingWriter
) -> s.ReservationOut:
    row = await get_scoped(session, Reservation, reservation_id, p.outlet_id, "Reservation")
    if row.status not in service.ACTIVE_RESERVATION:
        raise Conflict("This reservation cannot be cancelled")
    await service.set_reservation_status(session, p.outlet_id, row, "cancelled")
    return service.reservation_out(row, full_phone=p.can("customers.view_phone"))


@router.post("/reservations/{reservation_id}/no-show")
async def no_show(
    reservation_id: uuid.UUID, session: SessionDep, p: BookingWriter
) -> s.ReservationOut:
    row = await get_scoped(session, Reservation, reservation_id, p.outlet_id, "Reservation")
    if row.status != "confirmed":
        raise Conflict("Only confirmed reservations can be marked as no-show")
    await service.set_reservation_status(session, p.outlet_id, row, "no_show")
    return service.reservation_out(row, full_phone=p.can("customers.view_phone"))


@router.post("/reservations/{reservation_id}/seat")
async def seat_reservation(
    reservation_id: uuid.UUID, data: s.ReservationSeatIn, session: SessionDep, p: BookingWriter
) -> s.SessionOut:
    row = await get_scoped(session, Reservation, reservation_id, p.outlet_id, "Reservation")
    sitting = await service.seat_reservation(session, p.outlet_id, row, data.waiter_id or p.user_id)
    return await service.session_out(session, sitting)
