from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, created_col, outlet_fk, uuid_pk


class StaffProfile(Base):
    """Employment details kept next to the login account."""

    __tablename__ = "staff_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    employee_code: Mapped[str | None] = mapped_column(String(20))
    designation: Mapped[str | None] = mapped_column(String(60))
    employment: Mapped[str] = mapped_column(String(8), default="monthly")  # monthly or hourly
    base_pay: Mapped[int] = mapped_column(Integer, default=0)  # paise per month or per hour
    ot_multiplier_pct: Mapped[int] = mapped_column(Integer, default=150)
    weekly_off: Mapped[int | None]  # 0 is Monday
    tip_eligible: Mapped[bool] = mapped_column(default=False)
    pf_bp: Mapped[int] = mapped_column(Integer, default=0)  # share of base pay, basis points
    pt_flat: Mapped[int] = mapped_column(Integer, default=0)  # professional tax, paise
    joined_on: Mapped[date | None]
    left_on: Mapped[date | None]
    notes: Mapped[str | None] = mapped_column(Text)


class Shift(Base):
    __tablename__ = "shifts"
    __table_args__ = (Index("ix_shifts_outlet_start", "outlet_id", "starts_at"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    starts_at: Mapped[datetime]
    ends_at: Mapped[datetime]
    label: Mapped[str | None] = mapped_column(String(40))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )


class Attendance(Base):
    __tablename__ = "attendance"
    __table_args__ = (Index("ix_attendance_user_in", "user_id", "clock_in"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    shift_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("shifts.id", ondelete="SET NULL"))
    clock_in: Mapped[datetime]
    clock_out: Mapped[datetime | None]
    late_minutes: Mapped[int] = mapped_column(Integer, default=0)
    source: Mapped[str] = mapped_column(String(8), default="self")  # self or manager
    note: Mapped[str | None] = mapped_column(String(200))
    edited_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class LeaveRequest(Base):
    __tablename__ = "leave_requests"

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(10))  # casual, sick, paid, unpaid
    from_date: Mapped[date]
    to_date: Mapped[date]
    days: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(10), default="pending")
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    decided_at: Mapped[datetime | None]
    decision_note: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = created_col()


class TipShare(Base):
    """A slice of a bill's tip owed to one staff member."""

    __tablename__ = "tip_shares"
    __table_args__ = (Index("ix_tip_shares_user_day", "user_id", "day"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    bill_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bills.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    amount: Mapped[int] = mapped_column(Integer)
    day: Mapped[date]
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("payroll_runs.id", ondelete="SET NULL")
    )


class PayrollRun(Base):
    __tablename__ = "payroll_runs"
    __table_args__ = (UniqueConstraint("outlet_id", "month", name="uq_payroll_outlet_month"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    month: Mapped[str] = mapped_column(String(7))  # 2026-12
    status: Mapped[str] = mapped_column(String(10), default="draft")
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = created_col()
    finalized_at: Mapped[datetime | None]


class Payslip(Base):
    __tablename__ = "payslips"
    __table_args__ = (UniqueConstraint("run_id", "user_id", name="uq_payslip_run_user"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("payroll_runs.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(String(120))  # snapshot
    figures: Mapped[dict[str, Any]] = mapped_column(JSONB)
    adjustments: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    gross: Mapped[int] = mapped_column(Integer)
    deductions: Mapped[int] = mapped_column(Integer)
    net: Mapped[int] = mapped_column(Integer)
