"""Staff logic: accounts, roster, attendance, leave, tips, payroll and performance."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.calc import equal_parts
from app.billing.models import Bill
from app.core import flags, hooks, identity
from app.core.errors import Conflict, Forbidden, NotFound, Unprocessable
from app.core.models import Outlet, RefreshToken, Role, User, UserOutlet
from app.core.principals import StaffPrincipal
from app.core.security import hash_secret
from app.db import utcnow
from app.floor.models import SeatingSession
from app.orders.models import Feedback
from app.staff import payroll
from app.staff import schemas as s
from app.staff.models import (
    Attendance,
    LeaveRequest,
    PayrollRun,
    Payslip,
    Shift,
    StaffProfile,
    TipShare,
)

# ---- accounts ----------------------------------------------------------------------------------


async def staff_out(session: AsyncSession, users: list[User]) -> list[s.StaffOut]:
    if not users:
        return []
    ids = [u.id for u in users]
    roles = {r.id: r.name for r in await session.scalars(select(Role))}
    outlets: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for uo in await session.scalars(select(UserOutlet).where(UserOutlet.user_id.in_(ids))):
        outlets[uo.user_id].append(uo.outlet_id)
    profiles = {
        p.user_id: p
        for p in await session.scalars(select(StaffProfile).where(StaffProfile.user_id.in_(ids)))
    }
    return [
        s.StaffOut(
            id=u.id,
            name=u.name,
            email=u.email,
            phone=u.phone,
            role=roles[u.role_id],
            active=u.active,
            outlet_ids=outlets[u.id],
            last_login_at=u.last_login_at,
            profile=s.ProfileIn.model_validate(profiles[u.id], from_attributes=True)
            if u.id in profiles
            else None,
        )
        for u in users
    ]


async def staff_of_outlet(session: AsyncSession, outlet_id: uuid.UUID) -> list[User]:
    rows = await session.scalars(
        select(User)
        .join(UserOutlet, UserOutlet.user_id == User.id)
        .where(UserOutlet.outlet_id == outlet_id)
        .order_by(User.name)
    )
    return list(rows)


async def get_staff(session: AsyncSession, p: StaffPrincipal, user_id: uuid.UUID) -> User:
    user = await session.scalar(
        select(User)
        .join(UserOutlet, UserOutlet.user_id == User.id)
        .where(User.id == user_id, UserOutlet.outlet_id == p.outlet_id)
    )
    if user is None:
        raise NotFound("Staff member not found")
    return user


async def _check_role(session: AsyncSession, p: StaffPrincipal, role: str) -> Role:
    row = await session.scalar(select(Role).where(Role.name == role))
    if row is None:
        raise Unprocessable(f"Unknown role: {role}")
    if role == "owner" and p.role != "owner":
        raise Forbidden("Only an owner can give the owner role")
    return row


async def _check_unique(
    session: AsyncSession, email: str | None, phone: str | None, ignore: uuid.UUID | None = None
) -> None:
    clauses = []
    if email:
        clauses.append(User.email == email.lower())
    if phone:
        clauses.append(User.phone == phone)
    if not clauses:
        return
    q = select(User.id).where(or_(*clauses))
    if ignore:
        q = q.where(User.id != ignore)
    if await session.scalar(q) is not None:
        raise Conflict("Someone already uses that email or phone number")


def _outlets_for(p: StaffPrincipal, requested: list[uuid.UUID] | None) -> list[uuid.UUID]:
    wanted = requested or [p.outlet_id]
    if set(wanted) - set(p.outlet_ids):
        raise Forbidden("You can only add people to outlets you work in")
    return wanted


async def create_staff(session: AsyncSession, p: StaffPrincipal, data: s.StaffIn) -> User:
    await _check_role(session, p, data.role)
    await _check_unique(session, data.email, data.phone)
    user = await identity.create_user(
        session,
        name=data.name,
        role=data.role,
        outlet_ids=_outlets_for(p, data.outlet_ids),
        email=data.email,
        phone=data.phone,
        password=data.password,
        pin=data.pin,
    )
    values = data.profile.model_dump()
    if "tip_eligible" not in data.profile.model_fields_set:
        values["tip_eligible"] = data.role == "waiter"
    session.add(StaffProfile(user_id=user.id, outlet_id=p.outlet_id, **values))
    await session.flush()
    return user


async def update_staff(
    session: AsyncSession, p: StaffPrincipal, user: User, data: s.StaffPatch
) -> None:
    changes = data.model_dump(exclude_unset=True, exclude={"profile", "outlet_ids", "role"})
    await _check_unique(session, changes.get("email"), changes.get("phone"), user.id)
    if data.role:
        await _change_role(session, p, user, data.role)
    if changes.get("active") is False:
        await _deactivate(session, p, user)
    for key, value in changes.items():
        setattr(user, key, value.lower() if key == "email" and value else value)
    if data.outlet_ids is not None:
        await _set_outlets(session, p, user, data.outlet_ids)
    if data.profile is not None:
        profile = await session.get(StaffProfile, user.id)
        if profile is None:
            profile = StaffProfile(user_id=user.id, outlet_id=p.outlet_id)
            session.add(profile)
        for key, value in data.profile.model_dump(exclude_unset=True).items():
            setattr(profile, key, value)


async def _active_owner_count(session: AsyncSession) -> int:
    return int(
        await session.scalar(
            select(func.count())
            .select_from(User)
            .join(Role, Role.id == User.role_id)
            .where(Role.name == "owner", User.active.is_(True))
        )
        or 0
    )


async def _change_role(session: AsyncSession, p: StaffPrincipal, user: User, role: str) -> None:
    new = await _check_role(session, p, role)
    current = await session.get(Role, user.role_id)
    if current and current.name == "owner" and role != "owner":
        if p.role != "owner":
            raise Forbidden("Only an owner can change an owner's role")
        if await _active_owner_count(session) <= 1:
            raise Conflict("There must be at least one active owner")
    user.role_id = new.id


async def _deactivate(session: AsyncSession, p: StaffPrincipal, user: User) -> None:
    if user.id == p.user_id:
        raise Conflict("You cannot deactivate your own account")
    role = await session.get(Role, user.role_id)
    if role and role.name == "owner" and await _active_owner_count(session) <= 1:
        raise Conflict("There must be at least one active owner")
    now = utcnow()
    for token in await session.scalars(
        select(RefreshToken).where(
            RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None)
        )
    ):
        token.revoked_at = now


async def _set_outlets(
    session: AsyncSession, p: StaffPrincipal, user: User, wanted: list[uuid.UUID]
) -> None:
    if not wanted:
        raise Unprocessable("A staff member needs at least one outlet")
    if set(wanted) - set(p.outlet_ids):
        raise Forbidden("You can only manage outlets you work in")
    current = set(
        await session.scalars(select(UserOutlet.outlet_id).where(UserOutlet.user_id == user.id))
    )
    managed = set(p.outlet_ids)
    keep = (current - managed) | set(wanted)
    await session.execute(delete(UserOutlet).where(UserOutlet.user_id == user.id))
    for outlet_id in keep:
        session.add(UserOutlet(user_id=user.id, outlet_id=outlet_id))


async def set_secret(session: AsyncSession, user: User, data: s.SecretIn) -> None:
    if data.password:
        user.password_hash = hash_secret(data.password)
    else:
        assert data.pin
        user.pin_hash = hash_secret(data.pin)
    user.failed_attempts, user.locked_until = 0, None
    for token in await session.scalars(
        select(RefreshToken).where(
            RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None)
        )
    ):
        token.revoked_at = utcnow()


# ---- time helpers ------------------------------------------------------------------------------


async def outlet_zone(session: AsyncSession, outlet_id: uuid.UUID) -> ZoneInfo:
    outlet = await session.get(Outlet, outlet_id)
    return ZoneInfo(outlet.timezone if outlet else "Asia/Kolkata")


def local_day(moment: datetime, zone: ZoneInfo) -> date:
    return moment.astimezone(zone).date()


def day_window(day: date, zone: ZoneInfo) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time(), tzinfo=zone)
    return start, start + timedelta(days=1)


# ---- shifts ------------------------------------------------------------------------------------


async def shifts_out(session: AsyncSession, rows: list[Shift]) -> list[s.ShiftOut]:
    names = {
        u.id: u.name
        for u in await session.scalars(select(User).where(User.id.in_({r.user_id for r in rows})))
    }
    return [
        s.ShiftOut(
            id=r.id,
            user_id=r.user_id,
            user_name=names.get(r.user_id),
            starts_at=r.starts_at,
            ends_at=r.ends_at,
            label=r.label,
        )
        for r in rows
    ]


async def assert_no_shift_clash(
    session: AsyncSession,
    outlet_id: uuid.UUID,
    user_id: uuid.UUID,
    start: datetime,
    end: datetime,
    ignore: uuid.UUID | None = None,
) -> None:
    q = select(Shift.id).where(
        Shift.outlet_id == outlet_id,
        Shift.user_id == user_id,
        Shift.starts_at < end,
        Shift.ends_at > start,
    )
    if ignore:
        q = q.where(Shift.id != ignore)
    if await session.scalar(q) is not None:
        raise Conflict("This person already has a shift at that time")


async def copy_week(
    session: AsyncSession, p: StaffPrincipal, from_start: date, to_start: date
) -> list[Shift]:
    zone = await outlet_zone(session, p.outlet_id)
    first, last = (
        day_window(from_start, zone)[0],
        day_window(from_start + timedelta(days=6), zone)[1],
    )
    shift_days = (to_start - from_start).days
    created: list[Shift] = []
    for old in await session.scalars(
        select(Shift).where(
            Shift.outlet_id == p.outlet_id, Shift.starts_at >= first, Shift.starts_at < last
        )
    ):
        start = (old.starts_at.astimezone(zone) + timedelta(days=shift_days)).astimezone(UTC)
        end = (old.ends_at.astimezone(zone) + timedelta(days=shift_days)).astimezone(UTC)
        try:
            await assert_no_shift_clash(session, p.outlet_id, old.user_id, start, end)
        except Conflict:
            continue
        row = Shift(
            outlet_id=p.outlet_id,
            user_id=old.user_id,
            starts_at=start,
            ends_at=end,
            label=old.label,
            created_by=p.user_id,
        )
        session.add(row)
        created.append(row)
    await session.flush()
    return created


# ---- attendance --------------------------------------------------------------------------------


def minutes_of(row: Attendance) -> int | None:
    if row.clock_out is None:
        return None
    return int((row.clock_out - row.clock_in).total_seconds() // 60)


async def attendance_out(session: AsyncSession, rows: list[Attendance]) -> list[s.AttendanceOut]:
    names = {
        u.id: u.name
        for u in await session.scalars(select(User).where(User.id.in_({r.user_id for r in rows})))
    }
    return [
        s.AttendanceOut(
            id=r.id,
            user_id=r.user_id,
            user_name=names.get(r.user_id),
            clock_in=r.clock_in,
            clock_out=r.clock_out,
            late_minutes=r.late_minutes,
            minutes=minutes_of(r),
            source=r.source,
            note=r.note,
        )
        for r in rows
    ]


async def open_record(session: AsyncSession, user_id: uuid.UUID) -> Attendance | None:
    return await session.scalar(
        select(Attendance).where(Attendance.user_id == user_id, Attendance.clock_out.is_(None))
    )


async def clock_in(session: AsyncSession, p: StaffPrincipal) -> Attendance:
    if await open_record(session, p.user_id):
        raise Conflict("You are already clocked in")
    now = utcnow()
    shift = await session.scalar(
        select(Shift)
        .where(
            Shift.outlet_id == p.outlet_id,
            Shift.user_id == p.user_id,
            Shift.starts_at <= now + timedelta(hours=2),
            Shift.ends_at > now,
        )
        .order_by(Shift.starts_at)
    )
    late = 0
    if shift:
        grace = int(await flags.get_setting(session, p.outlet_id, "staff.late_grace_minutes"))
        late = max(int((now - shift.starts_at).total_seconds() // 60) - grace, 0)
    row = Attendance(
        outlet_id=p.outlet_id,
        user_id=p.user_id,
        shift_id=shift.id if shift else None,
        clock_in=now,
        late_minutes=late,
    )
    session.add(row)
    await session.flush()
    return row


async def clock_out(session: AsyncSession, p: StaffPrincipal) -> Attendance:
    row = await open_record(session, p.user_id)
    if row is None:
        raise Conflict("You are not clocked in")
    row.clock_out = utcnow()
    return row


async def assert_no_attendance_clash(
    session: AsyncSession,
    user_id: uuid.UUID,
    start: datetime,
    end: datetime | None,
    ignore: uuid.UUID | None = None,
) -> None:
    far = end or start + timedelta(hours=24)
    q = select(Attendance.id).where(
        Attendance.user_id == user_id,
        Attendance.clock_in < far,
        func.coalesce(Attendance.clock_out, datetime.max.replace(tzinfo=UTC)) > start,
    )
    if ignore:
        q = q.where(Attendance.id != ignore)
    if await session.scalar(q) is not None:
        raise Conflict("That overlaps another attendance record")


# ---- leave -------------------------------------------------------------------------------------


def year_start(day: date) -> date:
    return date(day.year if day.month >= 4 else day.year - 1, 4, 1)


async def leave_balance(
    session: AsyncSession, outlet_id: uuid.UUID, user_id: uuid.UUID, on: date
) -> s.BalanceOut:
    allowance = {
        k: int(v)
        for k, v in (await flags.get_setting(session, outlet_id, "staff.leave_allowance")).items()
    }
    start = year_start(on)
    taken: dict[str, int] = defaultdict(int)
    for row in await session.scalars(
        select(LeaveRequest).where(
            LeaveRequest.user_id == user_id,
            LeaveRequest.status == "approved",
            LeaveRequest.from_date >= start,
            LeaveRequest.from_date < date(start.year + 1, 4, 1),
        )
    ):
        taken[row.kind] += row.days
    return s.BalanceOut(
        year=f"{start.year}-{str(start.year + 1)[2:]}",
        allowance=allowance,
        taken=dict(taken),
        remaining={k: v - taken.get(k, 0) for k, v in allowance.items()},
    )


async def request_leave(
    session: AsyncSession, p: StaffPrincipal, data: s.LeaveIn, today: date
) -> LeaveRequest:
    overlap = await session.scalar(
        select(LeaveRequest.id).where(
            LeaveRequest.user_id == p.user_id,
            LeaveRequest.status.in_(["pending", "approved"]),
            LeaveRequest.from_date <= data.to_date,
            LeaveRequest.to_date >= data.from_date,
        )
    )
    if overlap:
        raise Conflict("You already have leave on some of these days")
    days = (data.to_date - data.from_date).days + 1
    if data.kind != "unpaid":
        balance = await leave_balance(session, p.outlet_id, p.user_id, data.from_date)
        if balance.remaining.get(data.kind, 0) < days:
            raise Unprocessable(f"Not enough {data.kind} leave left this year")
    row = LeaveRequest(
        outlet_id=p.outlet_id,
        user_id=p.user_id,
        kind=data.kind,
        from_date=data.from_date,
        to_date=data.to_date,
        days=days,
        reason=data.reason,
    )
    session.add(row)
    await session.flush()
    await hooks.fire("leave.requested", session, leave=row)
    return row


async def decide_leave(
    session: AsyncSession, p: StaffPrincipal, row: LeaveRequest, approve: bool, note: str | None
) -> None:
    if row.status != "pending":
        raise Conflict("This request has already been decided")
    if row.user_id == p.user_id:
        raise Forbidden("You cannot decide your own leave")
    if approve and row.kind != "unpaid":
        balance = await leave_balance(session, row.outlet_id, row.user_id, row.from_date)
        if balance.remaining.get(row.kind, 0) < row.days:
            raise Conflict("The balance no longer covers this request")
    row.status = "approved" if approve else "rejected"
    row.decided_by, row.decided_at, row.decision_note = p.user_id, utcnow(), note
    await hooks.fire("leave.decided", session, leave=row)


async def leave_out(session: AsyncSession, rows: list[LeaveRequest]) -> list[s.LeaveOut]:
    names = {
        u.id: u.name
        for u in await session.scalars(select(User).where(User.id.in_({r.user_id for r in rows})))
    }
    return [
        s.LeaveOut(
            id=r.id,
            user_id=r.user_id,
            user_name=names.get(r.user_id),
            kind=r.kind,
            from_date=r.from_date,
            to_date=r.to_date,
            days=r.days,
            reason=r.reason,
            status=r.status,
            decision_note=r.decision_note,
        )
        for r in rows
    ]


# ---- tips --------------------------------------------------------------------------------------


@hooks.on("bill.paid")
async def share_tips(session: AsyncSession, *, bill: Bill) -> None:
    if bill.tips <= 0:
        return
    if await session.scalar(select(TipShare.id).where(TipShare.bill_id == bill.id).limit(1)):
        return
    outlet = await session.get(Outlet, bill.outlet_id)
    zone = ZoneInfo(outlet.timezone if outlet else "Asia/Kolkata")
    day = local_day(utcnow(), zone)
    recipients = await _tip_recipients(session, bill, day, zone)
    for user_id, amount in zip(recipients, equal_parts(bill.tips, len(recipients)), strict=False):
        if amount:
            session.add(
                TipShare(
                    outlet_id=bill.outlet_id,
                    bill_id=bill.id,
                    user_id=user_id,
                    amount=amount,
                    day=day,
                )
            )


async def _tip_recipients(
    session: AsyncSession, bill: Bill, day: date, zone: ZoneInfo
) -> list[uuid.UUID]:
    eligible = {
        p.user_id
        for p in await session.scalars(
            select(StaffProfile)
            .join(User, User.id == StaffProfile.user_id)
            .where(StaffProfile.tip_eligible.is_(True), User.active.is_(True))
            .where(
                StaffProfile.user_id.in_(
                    select(UserOutlet.user_id).where(UserOutlet.outlet_id == bill.outlet_id)
                )
            )
        )
    }
    mode = str(await flags.get_setting(session, bill.outlet_id, "staff.tip_mode"))
    sitting = await session.get(SeatingSession, bill.session_id)
    if mode == "waiter" and sitting and sitting.waiter_id in eligible:
        return [sitting.waiter_id]
    start, end = day_window(day, zone)
    present = {
        uid
        for uid in await session.scalars(
            select(Attendance.user_id).where(
                Attendance.outlet_id == bill.outlet_id,
                Attendance.clock_in < end,
                func.coalesce(Attendance.clock_out, end) > start,
            )
        )
    }
    pool = sorted(eligible & present, key=str)
    return pool


@hooks.on("bill.voided")
async def drop_unpaid_tip_shares(session: AsyncSession, *, bill: Bill, **_: object) -> None:
    await session.execute(
        delete(TipShare).where(TipShare.bill_id == bill.id, TipShare.run_id.is_(None))
    )


# ---- payroll -----------------------------------------------------------------------------------


async def build_run(
    session: AsyncSession, p: StaffPrincipal, month: str, today: date
) -> PayrollRun:
    run = await session.scalar(
        select(PayrollRun).where(PayrollRun.outlet_id == p.outlet_id, PayrollRun.month == month)
    )
    if run and run.status == "finalized":
        raise Conflict("This month's payroll is finalised")
    first, last = payroll.month_bounds(month)
    carried: dict[uuid.UUID, list[dict[str, object]]] = {}
    if run is None:
        run = PayrollRun(outlet_id=p.outlet_id, month=month, created_by=p.user_id)
        session.add(run)
        await session.flush()
    else:
        for slip in await session.scalars(select(Payslip).where(Payslip.run_id == run.id)):
            carried[slip.user_id] = list(slip.adjustments)
        await session.execute(delete(Payslip).where(Payslip.run_id == run.id))
    zone = await outlet_zone(session, p.outlet_id)
    std = int(await flags.get_setting(session, p.outlet_id, "staff.standard_day_minutes"))
    window_start, window_end = day_window(first, zone)[0], day_window(last, zone)[1]
    rows = (
        await session.execute(
            select(User, StaffProfile)
            .join(StaffProfile, StaffProfile.user_id == User.id)
            .join(UserOutlet, UserOutlet.user_id == User.id)
            .where(UserOutlet.outlet_id == p.outlet_id)
            .order_by(User.name)
        )
    ).all()
    for user, profile in rows:
        if profile.left_on and profile.left_on < first:
            continue
        if not user.active and not profile.left_on:
            continue
        figures = payroll.compute(
            await _pay_input(
                session,
                user.id,
                profile,
                first,
                last,
                today,
                std,
                zone,
                window_start,
                window_end,
                run.id,
            )
        )
        adjustments = carried.get(user.id, [])
        adj_total = sum(int(str(a["amount"])) for a in adjustments)
        session.add(
            Payslip(
                run_id=run.id,
                user_id=user.id,
                name=user.name,
                figures=figures,
                adjustments=adjustments,
                gross=figures["gross"],
                deductions=figures["deductions"],
                net=figures["gross"] - figures["deductions"] + adj_total,
            )
        )
    await session.flush()
    return run


async def _pay_input(
    session: AsyncSession,
    user_id: uuid.UUID,
    profile: StaffProfile,
    first: date,
    last: date,
    today: date,
    std: int,
    zone: ZoneInfo,
    window_start: datetime,
    window_end: datetime,
    run_id: uuid.UUID,
) -> payroll.PayInput:
    present: dict[date, int] = defaultdict(int)
    for att in await session.scalars(
        select(Attendance).where(
            Attendance.user_id == user_id,
            Attendance.clock_in >= window_start,
            Attendance.clock_in < window_end,
            Attendance.clock_out.is_not(None),
        )
    ):
        present[local_day(att.clock_in, zone)] += minutes_of(att) or 0
    paid: set[date] = set()
    unpaid: set[date] = set()
    for leave in await session.scalars(
        select(LeaveRequest).where(
            LeaveRequest.user_id == user_id,
            LeaveRequest.status == "approved",
            LeaveRequest.from_date <= last,
            LeaveRequest.to_date >= first,
        )
    ):
        day = max(leave.from_date, first)
        while day <= min(leave.to_date, last):
            (unpaid if leave.kind == "unpaid" else paid).add(day)
            day += timedelta(days=1)
    tips = await session.scalar(
        select(func.coalesce(func.sum(TipShare.amount), 0)).where(
            TipShare.user_id == user_id,
            TipShare.day >= first,
            TipShare.day <= last,
            or_(TipShare.run_id.is_(None), TipShare.run_id == run_id),
        )
    )
    return payroll.PayInput(
        employment=profile.employment,
        base_pay=profile.base_pay,
        ot_multiplier_pct=profile.ot_multiplier_pct,
        pf_bp=profile.pf_bp,
        pt_flat=profile.pt_flat,
        weekly_off=profile.weekly_off,
        joined_on=profile.joined_on,
        left_on=profile.left_on,
        month_first=first,
        today=today,
        standard_day_minutes=std,
        tips=int(tips or 0),
        present=dict(present),
        paid_leave=paid,
        unpaid_leave=unpaid,
    )


async def add_adjustment(session: AsyncSession, run: PayrollRun, data: s.AdjustmentIn) -> Payslip:
    if run.status != "draft":
        raise Conflict("This payroll is finalised")
    slip = await session.scalar(
        select(Payslip).where(Payslip.run_id == run.id, Payslip.user_id == data.user_id)
    )
    if slip is None:
        raise NotFound("No payslip for that person in this run")
    slip.adjustments = [*slip.adjustments, {"label": data.label, "amount": data.amount}]
    slip.net = slip.gross - slip.deductions + sum(int(str(a["amount"])) for a in slip.adjustments)
    return slip


async def finalize(session: AsyncSession, run: PayrollRun) -> None:
    if run.status != "draft":
        raise Conflict("This payroll is already finalised")
    first, last = payroll.month_bounds(run.month)
    slips = list(await session.scalars(select(Payslip).where(Payslip.run_id == run.id)))
    for slip in slips:
        for share in await session.scalars(
            select(TipShare).where(
                TipShare.user_id == slip.user_id,
                TipShare.day >= first,
                TipShare.day <= last,
                TipShare.run_id.is_(None),
            )
        ):
            share.run_id = run.id
    run.status, run.finalized_at = "finalized", utcnow()
    await hooks.fire("payroll.finalized", session, run=run)


# ---- performance -------------------------------------------------------------------------------


async def performance(
    session: AsyncSession, outlet_id: uuid.UUID, first: date, last: date
) -> list[s.PerformanceRow]:
    zone = await outlet_zone(session, outlet_id)
    start, end = day_window(first, zone)[0], day_window(last, zone)[1]
    users = await staff_of_outlet(session, outlet_id)
    roles = {r.id: r.name for r in await session.scalars(select(Role))}
    visits = dict(
        (
            await session.execute(
                select(SeatingSession.waiter_id, func.count())
                .where(
                    SeatingSession.outlet_id == outlet_id,
                    SeatingSession.opened_at >= start,
                    SeatingSession.opened_at < end,
                    SeatingSession.waiter_id.is_not(None),
                )
                .group_by(SeatingSession.waiter_id)
            )
        )
        .tuples()
        .all()
    )
    sales = {
        uid: (count, total)
        for uid, count, total in (
            await session.execute(
                select(
                    SeatingSession.waiter_id, func.count(), func.coalesce(func.sum(Bill.total), 0)
                )
                .join(Bill, Bill.session_id == SeatingSession.id)
                .where(
                    Bill.outlet_id == outlet_id,
                    Bill.status == "paid",
                    Bill.paid_at >= start,
                    Bill.paid_at < end,
                    SeatingSession.waiter_id.is_not(None),
                )
                .group_by(SeatingSession.waiter_id)
            )
        ).all()
    }
    tips = dict(
        (
            await session.execute(
                select(TipShare.user_id, func.sum(TipShare.amount))
                .where(TipShare.outlet_id == outlet_id, TipShare.day >= first, TipShare.day <= last)
                .group_by(TipShare.user_id)
            )
        )
        .tuples()
        .all()
    )
    ratings = {
        uid: (float(avg), count)
        for uid, avg, count in (
            await session.execute(
                select(Feedback.waiter_id, func.avg(Feedback.rating), func.count())
                .where(
                    Feedback.outlet_id == outlet_id,
                    Feedback.created_at >= start,
                    Feedback.created_at < end,
                    Feedback.waiter_id.is_not(None),
                )
                .group_by(Feedback.waiter_id)
            )
        ).all()
    }
    minutes: dict[uuid.UUID, int] = defaultdict(int)
    late: dict[uuid.UUID, int] = defaultdict(int)
    for att in await session.scalars(
        select(Attendance).where(
            Attendance.outlet_id == outlet_id,
            Attendance.clock_in >= start,
            Attendance.clock_in < end,
        )
    ):
        minutes[att.user_id] += minutes_of(att) or 0
        late[att.user_id] += 1 if att.late_minutes > 0 else 0
    rows = []
    for u in users:
        count, total = sales.get(u.id, (0, 0))
        avg, rated = ratings.get(u.id, (None, 0))
        rows.append(
            s.PerformanceRow(
                user_id=u.id,
                name=u.name,
                role=roles[u.role_id],
                visits=visits.get(u.id, 0),
                sales=int(total),
                average_bill=int(total // count) if count else 0,
                tips=int(tips.get(u.id, 0)),
                rating=round(avg, 2) if avg is not None else None,
                ratings=rated,
                hours=round(minutes[u.id] / 60, 1),
                late_arrivals=late[u.id],
            )
        )
    return sorted(rows, key=lambda r: -r.sales)
