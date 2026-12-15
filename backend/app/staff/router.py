"""Staff API: accounts, roster, attendance, leave, payroll and performance."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func, select

from app.core.audit import audit
from app.core.auth import Staff, require
from app.core.crud import apply_patch, get_scoped
from app.core.errors import Conflict, Forbidden, NotFound, Unprocessable
from app.core.models import Outlet
from app.core.principals import StaffPrincipal
from app.core.timeutil import business_date
from app.db import SessionDep, utcnow
from app.staff import payroll, service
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

router = APIRouter(tags=["staff"])

Reader = Annotated[StaffPrincipal, Depends(require("staff.read"))]
Writer = Annotated[StaffPrincipal, Depends(require("staff.write"))]
AttendanceManager = Annotated[StaffPrincipal, Depends(require("attendance.manage"))]
LeaveApprover = Annotated[StaffPrincipal, Depends(require("leave.approve"))]
PayrollReader = Annotated[StaffPrincipal, Depends(require("payroll.read"))]
PayrollWriter = Annotated[StaffPrincipal, Depends(require("payroll.write"))]


async def _today(session: SessionDep, p: StaffPrincipal) -> date:
    outlet = await session.get(Outlet, p.outlet_id)
    return business_date(outlet.timezone if outlet else "Asia/Kolkata")


# ---- accounts ----------------------------------------------------------------------------------


@router.get("/staff")
async def list_staff(session: SessionDep, p: Reader) -> list[s.StaffOut]:
    return await service.staff_out(session, await service.staff_of_outlet(session, p.outlet_id))


@router.post("/staff", status_code=201)
async def create_staff(data: s.StaffIn, session: SessionDep, p: Writer) -> s.StaffOut:
    user = await service.create_staff(session, p, data)
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="staff.create",
        entity="user",
        entity_id=user.id,
        data={"role": data.role},
    )
    return (await service.staff_out(session, [user]))[0]


@router.get("/staff/{user_id}")
async def get_staff(user_id: uuid.UUID, session: SessionDep, p: Reader) -> s.StaffOut:
    user = await service.get_staff(session, p, user_id)
    return (await service.staff_out(session, [user]))[0]


@router.patch("/staff/{user_id}")
async def update_staff(
    user_id: uuid.UUID, data: s.StaffPatch, session: SessionDep, p: Writer
) -> s.StaffOut:
    user = await service.get_staff(session, p, user_id)
    await service.update_staff(session, p, user, data)
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="staff.update",
        entity="user",
        entity_id=user.id,
        data=data.model_dump(exclude_unset=True, mode="json"),
    )
    return (await service.staff_out(session, [user]))[0]


@router.post("/staff/{user_id}/secret", status_code=204)
async def reset_secret(
    user_id: uuid.UUID, data: s.SecretIn, session: SessionDep, p: Writer
) -> None:
    """Set a new password or PIN. Signs the person out everywhere."""
    user = await service.get_staff(session, p, user_id)
    await service.set_secret(session, user, data)
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="staff.reset_secret",
        entity="user",
        entity_id=user.id,
        data={"kind": "password" if data.password else "pin"},
    )


# ---- shifts ------------------------------------------------------------------------------------


@router.get("/shifts")
async def list_shifts(
    session: SessionDep, p: Reader, start: date, end: date, user_id: uuid.UUID | None = None
) -> list[s.ShiftOut]:
    zone = await service.outlet_zone(session, p.outlet_id)
    first, last = service.day_window(start, zone)[0], service.day_window(end, zone)[1]
    q = select(Shift).where(
        Shift.outlet_id == p.outlet_id, Shift.starts_at >= first, Shift.starts_at < last
    )
    if user_id:
        q = q.where(Shift.user_id == user_id)
    rows = list(await session.scalars(q.order_by(Shift.starts_at)))
    return await service.shifts_out(session, rows)


@router.get("/me/shifts")
async def my_shifts(
    session: SessionDep, p: Staff, days: Annotated[int, Query(ge=1, le=60)] = 14
) -> list[s.ShiftOut]:
    now = utcnow()
    rows = await session.scalars(
        select(Shift)
        .where(
            Shift.outlet_id == p.outlet_id,
            Shift.user_id == p.user_id,
            Shift.ends_at >= now,
            Shift.starts_at < now + timedelta(days=days),
        )
        .order_by(Shift.starts_at)
    )
    return await service.shifts_out(session, list(rows))


@router.post("/shifts", status_code=201)
async def create_shift(data: s.ShiftIn, session: SessionDep, p: Writer) -> s.ShiftOut:
    user = await service.get_staff(session, p, data.user_id)
    await service.assert_no_shift_clash(session, p.outlet_id, user.id, data.starts_at, data.ends_at)
    row = Shift(outlet_id=p.outlet_id, created_by=p.user_id, **data.model_dump())
    session.add(row)
    await session.flush()
    return (await service.shifts_out(session, [row]))[0]


@router.patch("/shifts/{shift_id}")
async def update_shift(
    shift_id: uuid.UUID, data: s.ShiftPatch, session: SessionDep, p: Writer
) -> s.ShiftOut:
    row = await get_scoped(session, Shift, shift_id, p.outlet_id, "Shift")
    changes = data.model_dump(exclude_unset=True)
    start, end = changes.get("starts_at", row.starts_at), changes.get("ends_at", row.ends_at)
    if end <= start:
        raise Unprocessable("A shift must end after it starts")
    await service.assert_no_shift_clash(session, p.outlet_id, row.user_id, start, end, row.id)
    apply_patch(row, changes)
    return (await service.shifts_out(session, [row]))[0]


@router.delete("/shifts/{shift_id}", status_code=204)
async def delete_shift(shift_id: uuid.UUID, session: SessionDep, p: Writer) -> None:
    row = await get_scoped(session, Shift, shift_id, p.outlet_id, "Shift")
    await session.delete(row)


@router.post("/shifts/copy-week", status_code=201)
async def copy_week(data: s.CopyWeekIn, session: SessionDep, p: Writer) -> dict[str, int]:
    """Repeat one week's roster in another week. Clashing shifts are skipped."""
    if data.to_start == data.from_start:
        raise Unprocessable("Pick a different week to copy into")
    created = await service.copy_week(session, p, data.from_start, data.to_start)
    return {"created": len(created)}


# ---- attendance --------------------------------------------------------------------------------


@router.post("/attendance/clock-in", status_code=201)
async def clock_in(session: SessionDep, p: Staff) -> s.AttendanceOut:
    row = await service.clock_in(session, p)
    return (await service.attendance_out(session, [row]))[0]


@router.post("/attendance/clock-out")
async def clock_out(session: SessionDep, p: Staff) -> s.AttendanceOut:
    row = await service.clock_out(session, p)
    return (await service.attendance_out(session, [row]))[0]


@router.get("/attendance/now")
async def who_is_in(session: SessionDep, p: Reader) -> list[s.AttendanceOut]:
    rows = await session.scalars(
        select(Attendance)
        .where(Attendance.outlet_id == p.outlet_id, Attendance.clock_out.is_(None))
        .order_by(Attendance.clock_in)
    )
    return await service.attendance_out(session, list(rows))


@router.get("/attendance")
async def list_attendance(
    session: SessionDep, p: Staff, start: date, end: date, user_id: uuid.UUID | None = None
) -> list[s.AttendanceOut]:
    """Everyone's records with staff.read; otherwise only your own."""
    if user_id != p.user_id and not p.can("staff.read"):
        if user_id is not None:
            raise Forbidden("Missing permission: staff.read")
        user_id = p.user_id
    zone = await service.outlet_zone(session, p.outlet_id)
    first, last = service.day_window(start, zone)[0], service.day_window(end, zone)[1]
    q = select(Attendance).where(
        Attendance.outlet_id == p.outlet_id,
        Attendance.clock_in >= first,
        Attendance.clock_in < last,
    )
    if user_id:
        q = q.where(Attendance.user_id == user_id)
    rows = await session.scalars(q.order_by(Attendance.clock_in.desc()))
    return await service.attendance_out(session, list(rows))


@router.post("/attendance", status_code=201)
async def add_attendance(
    data: s.AttendanceIn, session: SessionDep, p: AttendanceManager
) -> s.AttendanceOut:
    user = await service.get_staff(session, p, data.user_id)
    if data.clock_out and data.clock_out <= data.clock_in:
        raise Unprocessable("Clock out must be after clock in")
    await service.assert_no_attendance_clash(session, user.id, data.clock_in, data.clock_out)
    row = Attendance(
        outlet_id=p.outlet_id,
        user_id=user.id,
        clock_in=data.clock_in,
        clock_out=data.clock_out,
        note=data.note,
        source="manager",
        edited_by=p.user_id,
    )
    session.add(row)
    await session.flush()
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="attendance.add",
        entity="attendance",
        entity_id=row.id,
    )
    return (await service.attendance_out(session, [row]))[0]


@router.patch("/attendance/{attendance_id}")
async def edit_attendance(
    attendance_id: uuid.UUID, data: s.AttendancePatch, session: SessionDep, p: AttendanceManager
) -> s.AttendanceOut:
    row = await get_scoped(session, Attendance, attendance_id, p.outlet_id, "Attendance record")
    changes = data.model_dump(exclude_unset=True)
    start, end = changes.get("clock_in", row.clock_in), changes.get("clock_out", row.clock_out)
    if end is not None and end <= start:
        raise Unprocessable("Clock out must be after clock in")
    await service.assert_no_attendance_clash(session, row.user_id, start, end, row.id)
    apply_patch(row, changes)
    row.edited_by = p.user_id
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="attendance.edit",
        entity="attendance",
        entity_id=row.id,
        data=data.model_dump(exclude_unset=True, mode="json"),
    )
    return (await service.attendance_out(session, [row]))[0]


# ---- leave -------------------------------------------------------------------------------------


@router.post("/leave", status_code=201)
async def request_leave(data: s.LeaveIn, session: SessionDep, p: Staff) -> s.LeaveOut:
    row = await service.request_leave(session, p, data, await _today(session, p))
    return (await service.leave_out(session, [row]))[0]


@router.get("/leave")
async def list_leave(
    session: SessionDep, p: Staff, status: str | None = None, mine: bool = False
) -> list[s.LeaveOut]:
    q = select(LeaveRequest).where(LeaveRequest.outlet_id == p.outlet_id)
    if mine or not p.can("leave.approve"):
        q = q.where(LeaveRequest.user_id == p.user_id)
    if status:
        q = q.where(LeaveRequest.status == status)
    rows = await session.scalars(q.order_by(LeaveRequest.created_at.desc()).limit(200))
    return await service.leave_out(session, list(rows))


@router.get("/leave/balance")
async def leave_balance(
    session: SessionDep, p: Staff, user_id: uuid.UUID | None = None
) -> s.BalanceOut:
    target = user_id or p.user_id
    if target != p.user_id and not p.can("staff.read"):
        raise Forbidden("Missing permission: staff.read")
    return await service.leave_balance(session, p.outlet_id, target, await _today(session, p))


@router.post("/leave/{leave_id}/decide")
async def decide_leave(
    leave_id: uuid.UUID, data: s.DecideIn, session: SessionDep, p: LeaveApprover
) -> s.LeaveOut:
    row = await get_scoped(session, LeaveRequest, leave_id, p.outlet_id, "Leave request")
    await service.decide_leave(session, p, row, data.approve, data.note)
    return (await service.leave_out(session, [row]))[0]


@router.post("/leave/{leave_id}/cancel")
async def cancel_leave(leave_id: uuid.UUID, session: SessionDep, p: Staff) -> s.LeaveOut:
    row = await get_scoped(session, LeaveRequest, leave_id, p.outlet_id, "Leave request")
    if row.user_id != p.user_id:
        raise NotFound("Leave request not found")
    if row.status not in {"pending", "approved"}:
        raise Conflict("This request can no longer be cancelled")
    if row.status == "approved" and row.from_date <= await _today(session, p):
        raise Conflict("Leave that has started cannot be cancelled. Ask your manager.")
    row.status = "cancelled"
    return (await service.leave_out(session, [row]))[0]


# ---- payroll -----------------------------------------------------------------------------------


async def _run_out(session: SessionDep, run: PayrollRun) -> s.RunOut:
    slips = list(
        await session.scalars(
            select(Payslip).where(Payslip.run_id == run.id).order_by(Payslip.name)
        )
    )
    out = [s.PayslipOut.model_validate(x, from_attributes=True) for x in slips]
    return s.RunOut(
        id=run.id,
        month=run.month,
        status=run.status,
        finalized_at=run.finalized_at,
        total_net=sum(x.net for x in out),
        payslips=out,
    )


@router.get("/payroll/runs")
async def list_runs(session: SessionDep, p: PayrollReader) -> list[dict[str, object]]:
    rows = await session.scalars(
        select(PayrollRun)
        .where(PayrollRun.outlet_id == p.outlet_id)
        .order_by(PayrollRun.month.desc())
    )
    return [{"id": str(r.id), "month": r.month, "status": r.status} for r in rows]


@router.post("/payroll/runs", status_code=201)
async def build_run(data: s.RunIn, session: SessionDep, p: PayrollWriter) -> s.RunOut:
    """Work out a month's pay. Running it again on a draft recalculates and keeps adjustments."""
    run = await service.build_run(session, p, data.month, await _today(session, p))
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="payroll.build",
        entity="payroll_run",
        entity_id=run.id,
        data={"month": data.month},
    )
    return await _run_out(session, run)


@router.get("/payroll/runs/{run_id}")
async def get_run(run_id: uuid.UUID, session: SessionDep, p: PayrollReader) -> s.RunOut:
    run = await get_scoped(session, PayrollRun, run_id, p.outlet_id, "Payroll run")
    return await _run_out(session, run)


@router.post("/payroll/runs/{run_id}/adjustments", status_code=201)
async def add_adjustment(
    run_id: uuid.UUID, data: s.AdjustmentIn, session: SessionDep, p: PayrollWriter
) -> s.RunOut:
    run = await get_scoped(session, PayrollRun, run_id, p.outlet_id, "Payroll run")
    await service.add_adjustment(session, run, data)
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="payroll.adjust",
        entity="payroll_run",
        entity_id=run.id,
        data=data.model_dump(mode="json"),
    )
    return await _run_out(session, run)


@router.post("/payroll/runs/{run_id}/finalize")
async def finalize_run(run_id: uuid.UUID, session: SessionDep, p: PayrollWriter) -> s.RunOut:
    run = await get_scoped(session, PayrollRun, run_id, p.outlet_id, "Payroll run")
    await service.finalize(session, run)
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="payroll.finalize",
        entity="payroll_run",
        entity_id=run.id,
        data={"month": run.month},
    )
    return await _run_out(session, run)


@router.get("/payroll/runs/{run_id}/payslips/{user_id}.pdf")
async def payslip_pdf(
    run_id: uuid.UUID, user_id: uuid.UUID, session: SessionDep, p: Staff
) -> Response:
    """Payroll staff can open any payslip; everyone else only their own."""
    if user_id != p.user_id and not p.can("payroll.read"):
        raise Forbidden("Missing permission: payroll.read")
    run = await get_scoped(session, PayrollRun, run_id, p.outlet_id, "Payroll run")
    slip = await session.scalar(
        select(Payslip).where(Payslip.run_id == run.id, Payslip.user_id == user_id)
    )
    if slip is None:
        raise NotFound("Payslip not found")
    if run.status != "finalized" and user_id == p.user_id and not p.can("payroll.read"):
        raise Conflict("Your payslip is not ready yet")
    outlet = await session.get(Outlet, p.outlet_id)
    profile = await session.get(StaffProfile, user_id)
    pdf = payroll.render_payslip(
        (outlet.legal_name or outlet.name) if outlet else "",
        run.month,
        slip.name,
        profile.designation if profile else None,
        slip.figures,
        slip.adjustments,
        slip.net,
    )
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="payslip-{run.month}.pdf"'},
    )


# ---- performance and tips ----------------------------------------------------------------------


@router.get("/staff-performance")
async def staff_performance(
    session: SessionDep, p: Reader, start: date, end: date
) -> list[s.PerformanceRow]:
    if end < start:
        raise Unprocessable("The end date is before the start date")
    return await service.performance(session, p.outlet_id, start, end)


@router.get("/me/tips")
async def my_tips(session: SessionDep, p: Staff, start: date, end: date) -> dict[str, int]:
    total = await session.scalar(
        select(func.coalesce(func.sum(TipShare.amount), 0)).where(
            TipShare.user_id == p.user_id, TipShare.day >= start, TipShare.day <= end
        )
    )
    return {"tips": int(total or 0)}
