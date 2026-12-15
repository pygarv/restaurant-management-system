"""Floor logic: tables, seating sessions and reservations."""

from __future__ import annotations

import secrets
import uuid
from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import flags, hooks
from app.core.errors import Conflict, NotFound, Unprocessable
from app.core.models import User, UserOutlet
from app.core.phone import mask_phone, normalize_phone
from app.core.realtime import emit
from app.core.security import decrypt, encrypt, keyed_hash
from app.db import utcnow
from app.floor import schemas as s
from app.floor.models import Reservation, SeatingSession, Section, SessionTable, Table

ACTIVE_RESERVATION = ("requested", "confirmed")
SOON = timedelta(minutes=60)
MAX_DURATION = 480


def new_qr_token() -> str:
    return secrets.token_urlsafe(16)


def floor_channel(outlet_id: uuid.UUID) -> str:
    return f"outlet:{outlet_id}:floor"


def reservation_channel(outlet_id: uuid.UUID) -> str:
    return f"outlet:{outlet_id}:reservations"


# ---- tables ------------------------------------------------------------------------------------


async def check_section(
    session: AsyncSession, outlet_id: uuid.UUID, section_id: uuid.UUID | None
) -> None:
    if section_id is None:
        return
    found = await session.scalar(
        select(Section.id).where(Section.id == section_id, Section.outlet_id == outlet_id)
    )
    if found is None:
        raise Unprocessable("Section not found")


async def number_taken(
    session: AsyncSession, outlet_id: uuid.UUID, number: int, ignore: uuid.UUID | None = None
) -> bool:
    q = select(Table.id).where(Table.outlet_id == outlet_id, Table.number == number)
    if ignore:
        q = q.where(Table.id != ignore)
    return await session.scalar(q) is not None


async def create_tables(
    session: AsyncSession,
    outlet_id: uuid.UUID,
    count: int,
    seats: int,
    section_id: uuid.UUID | None,
    start_number: int | None,
) -> list[Table]:
    await check_section(session, outlet_id, section_id)
    if start_number is None:
        top = await session.scalar(
            select(func.max(Table.number)).where(Table.outlet_id == outlet_id)
        )
        start_number = (top or 0) + 1
    rows = [
        Table(
            outlet_id=outlet_id,
            number=start_number + i,
            seats=seats,
            section_id=section_id,
            qr_token=new_qr_token(),
        )
        for i in range(count)
    ]
    taken = await session.scalars(
        select(Table.number).where(
            Table.outlet_id == outlet_id,
            Table.number.between(start_number, start_number + count - 1),
        )
    )
    clash = sorted(taken.all())
    if clash:
        raise Conflict(f"Table numbers already in use: {', '.join(map(str, clash))}")
    session.add_all(rows)
    await session.flush()
    return rows


# ---- sessions ----------------------------------------------------------------------------------


async def open_session_ids_for_tables(
    session: AsyncSession, outlet_id: uuid.UUID, table_ids: list[uuid.UUID] | None = None
) -> dict[uuid.UUID, uuid.UUID]:
    """Map table id to the open session using it, counting merged tables."""
    primary = select(SeatingSession.table_id, SeatingSession.id).where(
        SeatingSession.outlet_id == outlet_id, SeatingSession.status == "open"
    )
    merged = (
        select(SessionTable.table_id, SessionTable.session_id)
        .join(SeatingSession, SeatingSession.id == SessionTable.session_id)
        .where(SeatingSession.outlet_id == outlet_id, SeatingSession.status == "open")
    )
    result: dict[uuid.UUID, uuid.UUID] = {}
    for query in (primary, merged):
        for table_id, session_id in (await session.execute(query)).all():
            if table_ids is None or table_id in table_ids:
                result[table_id] = session_id
    return result


async def seat(
    session: AsyncSession,
    outlet_id: uuid.UUID,
    table: Table,
    *,
    guests: int | None = None,
    waiter_id: uuid.UUID | None = None,
    source: str = "staff",
    customer_id: uuid.UUID | None = None,
) -> SeatingSession:
    if not table.active:
        raise Conflict("This table is not in use")
    if table.id in await open_session_ids_for_tables(session, outlet_id, [table.id]):
        raise Conflict("This table already has a party")
    if waiter_id:
        await check_waiter(session, outlet_id, waiter_id)
    row = SeatingSession(
        outlet_id=outlet_id,
        table_id=table.id,
        guests=guests,
        waiter_id=waiter_id,
        source=source,
        customer_id=customer_id,
    )
    session.add(row)
    table.needs_cleaning = False
    await session.flush()
    await emit(
        session,
        outlet_id,
        floor_channel(outlet_id),
        "table.seated",
        {"table_id": str(table.id), "session_id": str(row.id)},
    )
    await hooks.fire("session.opened", session, session_row=row)
    return row


async def check_waiter(session: AsyncSession, outlet_id: uuid.UUID, user_id: uuid.UUID) -> None:
    found = await session.scalar(
        select(User.id)
        .join(UserOutlet, UserOutlet.user_id == User.id)
        .where(User.id == user_id, User.active.is_(True), UserOutlet.outlet_id == outlet_id)
    )
    if found is None:
        raise Unprocessable("That staff member does not work at this outlet")


async def get_open_session(
    session: AsyncSession, outlet_id: uuid.UUID, session_id: uuid.UUID
) -> SeatingSession:
    row = await session.get(SeatingSession, session_id)
    if row is None or row.outlet_id != outlet_id:
        raise NotFound("Session not found")
    if row.status != "open":
        raise Conflict("This session is already closed")
    return row


async def session_table_ids(session: AsyncSession, session_id: uuid.UUID) -> list[uuid.UUID]:
    extra = await session.scalars(
        select(SessionTable.table_id).where(SessionTable.session_id == session_id)
    )
    return list(extra)


async def session_out(session: AsyncSession, row: SeatingSession) -> s.SessionOut:
    out = s.SessionOut.model_validate(row)
    out.table_ids = [row.table_id, *await session_table_ids(session, row.id)]
    return out


async def move_session(
    session: AsyncSession, outlet_id: uuid.UUID, row: SeatingSession, target: Table
) -> None:
    busy = await open_session_ids_for_tables(session, outlet_id, [target.id])
    if target.id in busy and busy[target.id] != row.id:
        raise Conflict("The target table already has a party")
    if target.id == row.table_id:
        return
    previous = await session.get(Table, row.table_id)
    row.table_id = target.id
    if previous:
        previous.needs_cleaning = False
    await hooks.fire("session.moved", session, session_row=row)
    await emit(
        session,
        outlet_id,
        floor_channel(outlet_id),
        "table.moved",
        {
            "session_id": str(row.id),
            "from": str(previous.id) if previous else None,
            "to": str(target.id),
        },
    )


async def merge_tables(
    session: AsyncSession, outlet_id: uuid.UUID, row: SeatingSession, tables: list[Table]
) -> None:
    ids = [t.id for t in tables]
    busy = await open_session_ids_for_tables(session, outlet_id, ids)
    for table in tables:
        owner = busy.get(table.id)
        if owner is not None and owner != row.id:
            raise Conflict(f"Table {table.number} already has a party")
    existing = set(await session_table_ids(session, row.id)) | {row.table_id}
    for table in tables:
        if table.id not in existing:
            session.add(SessionTable(session_id=row.id, table_id=table.id))
    await session.flush()
    await emit(
        session,
        outlet_id,
        floor_channel(outlet_id),
        "table.merged",
        {"session_id": str(row.id), "table_ids": [str(i) for i in ids]},
    )


async def close_session(session: AsyncSession, outlet_id: uuid.UUID, row: SeatingSession) -> None:
    """Close a party. Other modules may refuse through the session.closing hook."""
    await hooks.fire("session.closing", session, session_row=row)
    row.status = "closed"
    row.closed_at = utcnow()
    table_ids = [row.table_id, *await session_table_ids(session, row.id)]
    tables = await session.scalars(select(Table).where(Table.id.in_(table_ids)))
    for table in tables:
        table.needs_cleaning = True
    await emit(
        session,
        outlet_id,
        floor_channel(outlet_id),
        "table.closed",
        {"session_id": str(row.id), "table_ids": [str(i) for i in table_ids]},
    )
    await hooks.fire("session.closed", session, session_row=row)


# ---- floor view --------------------------------------------------------------------------------


async def floor_view(session: AsyncSession, outlet_id: uuid.UUID) -> s.FloorOut:
    sections = (
        await session.scalars(
            select(Section)
            .where(Section.outlet_id == outlet_id, Section.active.is_(True))
            .order_by(Section.sort_order, Section.name)
        )
    ).all()
    tables = (
        await session.scalars(
            select(Table)
            .where(Table.outlet_id == outlet_id, Table.active.is_(True))
            .order_by(Table.number)
        )
    ).all()
    busy = await open_session_ids_for_tables(session, outlet_id)
    session_ids = set(busy.values())
    rows = (
        {
            r.id: r
            for r in await session.scalars(
                select(SeatingSession).where(SeatingSession.id.in_(session_ids))
            )
        }
        if session_ids
        else {}
    )
    extras: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for table_id, session_id in busy.items():
        if rows[session_id].table_id != table_id:
            extras[session_id].append(table_id)
    upcoming = await upcoming_by_table(session, outlet_id)
    out: list[s.FloorTable] = []
    for table in tables:
        sid = busy.get(table.id)
        sess = rows.get(sid) if sid else None
        state: s.TableState = "free"
        if sess is not None:
            state = "occupied"
        elif table.needs_cleaning:
            state = "cleaning"
        elif table.id in upcoming:
            state = "reserved"
        item = s.FloorTable(table=s.TableOut.model_validate(table), state=state)
        if sess is not None:
            item.session = s.SessionOut.model_validate(sess)
            item.session.table_ids = [sess.table_id, *extras.get(sess.id, [])]
        if table.id in upcoming:
            item.reservation = upcoming[table.id]
        out.append(item)
    return s.FloorOut(sections=[s.SectionOut.model_validate(x) for x in sections], tables=out)


async def upcoming_by_table(
    session: AsyncSession, outlet_id: uuid.UUID
) -> dict[uuid.UUID, s.UpcomingReservation]:
    now = utcnow()
    rows = await session.scalars(
        select(Reservation)
        .where(
            Reservation.outlet_id == outlet_id,
            Reservation.status == "confirmed",
            Reservation.table_id.is_not(None),
            Reservation.starts_at <= now + SOON,
            Reservation.starts_at > now - timedelta(minutes=MAX_DURATION),
        )
        .order_by(Reservation.starts_at)
    )
    result: dict[uuid.UUID, s.UpcomingReservation] = {}
    for r in rows:
        running = r.starts_at + timedelta(minutes=r.duration_minutes) > now
        if running and r.table_id and r.table_id not in result:
            result[r.table_id] = s.UpcomingReservation(
                id=r.id, name=r.name, guests=r.guests, starts_at=r.starts_at
            )
    return result


# ---- reservations ------------------------------------------------------------------------------


def reservation_out(row: Reservation, *, full_phone: bool) -> s.ReservationOut:
    phone = decrypt(row.phone_enc)
    return s.ReservationOut(
        id=row.id,
        name=row.name,
        phone=phone if full_phone else mask_phone(phone),
        guests=row.guests,
        starts_at=row.starts_at,
        duration_minutes=row.duration_minutes,
        table_id=row.table_id,
        status=row.status,
        notes=row.notes,
        source=row.source,
        session_id=row.session_id,
    )


async def free_tables(
    session: AsyncSession,
    outlet_id: uuid.UUID,
    starts_at: datetime,
    duration_minutes: int,
    guests: int,
    ignore: uuid.UUID | None = None,
) -> list[Table]:
    """Active tables that fit the party and have no confirmed booking overlapping the slot."""
    end = starts_at + timedelta(minutes=duration_minutes)
    tables = (
        await session.scalars(
            select(Table)
            .where(Table.outlet_id == outlet_id, Table.active.is_(True), Table.seats >= guests)
            .order_by(Table.seats, Table.number)
        )
    ).all()
    query = select(Reservation.table_id, Reservation.starts_at, Reservation.duration_minutes).where(
        Reservation.outlet_id == outlet_id,
        Reservation.status == "confirmed",
        Reservation.table_id.is_not(None),
        Reservation.starts_at < end,
        Reservation.starts_at > starts_at - timedelta(minutes=MAX_DURATION),
    )
    if ignore:
        query = query.where(Reservation.id != ignore)
    booked = await session.execute(query)
    blocked = {
        table_id
        for table_id, begin, minutes in booked.all()
        if begin + timedelta(minutes=minutes) > starts_at
    }
    return [t for t in tables if t.id not in blocked]


async def assert_table_free(
    session: AsyncSession,
    outlet_id: uuid.UUID,
    table_id: uuid.UUID,
    starts_at: datetime,
    duration_minutes: int,
    guests: int,
    ignore: uuid.UUID | None = None,
) -> None:
    free = await free_tables(session, outlet_id, starts_at, duration_minutes, guests, ignore)
    if table_id not in {t.id for t in free}:
        raise Conflict("That table is taken at this time or too small for the party")


async def create_reservation(
    session: AsyncSession,
    outlet_id: uuid.UUID,
    data: s.ReservationIn,
    *,
    source: str,
    created_by: uuid.UUID | None = None,
) -> Reservation:
    await flags.require_flag(session, outlet_id, "reservations")
    if data.starts_at <= utcnow() - timedelta(minutes=30):
        raise Unprocessable("Reservation time is in the past")
    phone = normalize_phone(data.phone)
    status = "confirmed" if source == "staff" else "requested"
    if data.table_id:
        await assert_table_free(
            session, outlet_id, data.table_id, data.starts_at, data.duration_minutes, data.guests
        )
    row = Reservation(
        outlet_id=outlet_id,
        name=data.name.strip(),
        phone_enc=encrypt(phone),
        phone_hash=keyed_hash(phone),
        guests=data.guests,
        starts_at=data.starts_at,
        duration_minutes=data.duration_minutes,
        table_id=data.table_id,
        status=status,
        notes=data.notes,
        source=source,
        created_by=created_by,
    )
    session.add(row)
    await session.flush()
    await emit(
        session,
        outlet_id,
        reservation_channel(outlet_id),
        "reservation.created",
        {"id": str(row.id), "status": status},
    )
    await hooks.fire("reservation.created", session, reservation=row)
    return row


async def update_reservation(
    session: AsyncSession, outlet_id: uuid.UUID, row: Reservation, data: s.ReservationPatch
) -> None:
    if row.status not in ACTIVE_RESERVATION:
        raise Conflict("Only pending or confirmed reservations can be changed")
    changes = data.model_dump(exclude_unset=True)
    if changes.get("phone"):
        phone = normalize_phone(changes.pop("phone"))
        row.phone_enc, row.phone_hash = encrypt(phone), keyed_hash(phone)
    changes.pop("phone", None)
    for key in ("name", "guests", "starts_at", "duration_minutes", "notes", "table_id"):
        if key in changes:
            setattr(row, key, changes[key])
    if row.table_id and row.status == "confirmed":
        await assert_table_free(
            session,
            outlet_id,
            row.table_id,
            row.starts_at,
            row.duration_minutes,
            row.guests,
            row.id,
        )
    await emit(
        session,
        outlet_id,
        reservation_channel(outlet_id),
        "reservation.updated",
        {"id": str(row.id)},
    )


async def set_reservation_status(
    session: AsyncSession, outlet_id: uuid.UUID, row: Reservation, status: str
) -> None:
    row.status = status
    await emit(
        session,
        outlet_id,
        reservation_channel(outlet_id),
        f"reservation.{status}",
        {"id": str(row.id), "status": status},
    )
    await hooks.fire(f"reservation.{status}", session, reservation=row)


async def confirm_reservation(
    session: AsyncSession,
    outlet_id: uuid.UUID,
    row: Reservation,
    table_id: uuid.UUID | None,
) -> None:
    if row.status not in ACTIVE_RESERVATION:
        raise Conflict("This reservation cannot be confirmed")
    chosen = table_id or row.table_id
    if chosen is None:
        raise Unprocessable("Choose a table to confirm this reservation")
    await assert_table_free(
        session, outlet_id, chosen, row.starts_at, row.duration_minutes, row.guests, row.id
    )
    row.table_id = chosen
    await set_reservation_status(session, outlet_id, row, "confirmed")


async def seat_reservation(
    session: AsyncSession, outlet_id: uuid.UUID, row: Reservation, waiter_id: uuid.UUID | None
) -> SeatingSession:
    if row.status != "confirmed" or row.table_id is None:
        raise Conflict("Only a confirmed reservation with a table can be seated")
    table = await session.get(Table, row.table_id)
    if table is None:
        raise NotFound("Table not found")
    sitting = await seat(
        session,
        outlet_id,
        table,
        guests=row.guests,
        waiter_id=waiter_id,
        customer_id=row.customer_id,
    )
    row.session_id = sitting.id
    await set_reservation_status(session, outlet_id, row, "seated")
    return sitting


async def mark_no_shows(session: AsyncSession, outlet_id: uuid.UUID) -> int:
    """Confirmed bookings left unseated past the hold window become no-shows."""
    hold = int(await flags.get_setting(session, outlet_id, "reservations.hold_minutes"))
    cutoff = utcnow() - timedelta(minutes=hold)
    rows = (
        await session.scalars(
            select(Reservation).where(
                Reservation.outlet_id == outlet_id,
                Reservation.status == "confirmed",
                Reservation.starts_at < cutoff,
            )
        )
    ).all()
    for row in rows:
        await set_reservation_status(session, outlet_id, row, "no_show")
    return len(rows)


async def reopen_session(session: AsyncSession, outlet_id: uuid.UUID, row: SeatingSession) -> None:
    """Undo a close, for example when a paid bill is voided. The table must still be free."""
    if row.status != "closed":
        return
    busy = await open_session_ids_for_tables(session, outlet_id, [row.table_id])
    if row.table_id in busy:
        raise Conflict("The table has a new party, so this visit cannot be reopened")
    row.status = "open"
    row.closed_at = None
    table = await session.get(Table, row.table_id)
    if table:
        table.needs_cleaning = False
    await emit(
        session,
        outlet_id,
        floor_channel(outlet_id),
        "table.seated",
        {"table_id": str(row.table_id), "session_id": str(row.id)},
    )
