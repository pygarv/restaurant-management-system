from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field, model_validator

Kind = Literal["casual", "sick", "paid", "unpaid"]


class ProfileIn(BaseModel):
    employee_code: str | None = Field(default=None, max_length=20)
    designation: str | None = Field(default=None, max_length=60)
    employment: Literal["monthly", "hourly"] = "monthly"
    base_pay: int = Field(default=0, ge=0)
    ot_multiplier_pct: int = Field(default=150, ge=100, le=300)
    weekly_off: int | None = Field(default=None, ge=0, le=6)
    tip_eligible: bool = False
    pf_bp: int = Field(default=0, ge=0, le=5000)
    pt_flat: int = Field(default=0, ge=0)
    joined_on: date | None = None
    left_on: date | None = None
    notes: str | None = None


class ProfilePatch(BaseModel):
    employee_code: str | None = Field(default=None, max_length=20)
    designation: str | None = Field(default=None, max_length=60)
    employment: Literal["monthly", "hourly"] | None = None
    base_pay: int | None = Field(default=None, ge=0)
    ot_multiplier_pct: int | None = Field(default=None, ge=100, le=300)
    weekly_off: int | None = Field(default=None, ge=0, le=6)
    tip_eligible: bool | None = None
    pf_bp: int | None = Field(default=None, ge=0, le=5000)
    pt_flat: int | None = Field(default=None, ge=0)
    joined_on: date | None = None
    left_on: date | None = None
    notes: str | None = None


class StaffIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    role: str
    email: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=20)
    password: str | None = Field(default=None, min_length=8, max_length=128)
    pin: str | None = Field(default=None, pattern=r"^\d{4,6}$")
    outlet_ids: list[uuid.UUID] | None = None
    profile: ProfileIn = Field(default_factory=ProfileIn)

    @model_validator(mode="after")
    def needs_a_way_in(self) -> StaffIn:
        if not (self.password or self.pin):
            raise ValueError("Give a password or a PIN so this person can sign in")
        return self


class StaffPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    role: str | None = None
    email: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=20)
    active: bool | None = None
    outlet_ids: list[uuid.UUID] | None = None
    profile: ProfilePatch | None = None


class SecretIn(BaseModel):
    password: str | None = Field(default=None, min_length=8, max_length=128)
    pin: str | None = Field(default=None, pattern=r"^\d{4,6}$")

    @model_validator(mode="after")
    def one_of(self) -> SecretIn:
        if bool(self.password) == bool(self.pin):
            raise ValueError("Give either a password or a PIN")
        return self


class StaffOut(BaseModel):
    id: uuid.UUID
    name: str
    email: str | None
    phone: str | None
    role: str
    active: bool
    outlet_ids: list[uuid.UUID]
    last_login_at: datetime | None
    profile: ProfileIn | None


class ShiftIn(BaseModel):
    user_id: uuid.UUID
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    label: str | None = Field(default=None, max_length=40)

    @model_validator(mode="after")
    def ordered(self) -> ShiftIn:
        if self.ends_at <= self.starts_at:
            raise ValueError("A shift must end after it starts")
        return self


class ShiftPatch(BaseModel):
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None
    label: str | None = Field(default=None, max_length=40)


class ShiftOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    user_name: str | None = None
    starts_at: datetime
    ends_at: datetime
    label: str | None


class CopyWeekIn(BaseModel):
    from_start: date
    to_start: date


class AttendanceIn(BaseModel):
    user_id: uuid.UUID
    clock_in: AwareDatetime
    clock_out: AwareDatetime | None = None
    note: str | None = Field(default=None, max_length=200)


class AttendancePatch(BaseModel):
    clock_in: AwareDatetime | None = None
    clock_out: AwareDatetime | None = None
    note: str | None = Field(default=None, max_length=200)


class AttendanceOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    user_name: str | None = None
    clock_in: datetime
    clock_out: datetime | None
    late_minutes: int
    minutes: int | None
    source: str
    note: str | None


class LeaveIn(BaseModel):
    kind: Kind
    from_date: date
    to_date: date
    reason: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def ordered(self) -> LeaveIn:
        if self.to_date < self.from_date:
            raise ValueError("The last day is before the first day")
        return self


class DecideIn(BaseModel):
    approve: bool
    note: str | None = Field(default=None, max_length=300)


class LeaveOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    user_name: str | None = None
    kind: str
    from_date: date
    to_date: date
    days: int
    reason: str | None
    status: str
    decision_note: str | None


class BalanceOut(BaseModel):
    year: str
    allowance: dict[str, int]
    taken: dict[str, int]
    remaining: dict[str, int]


class RunIn(BaseModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")


class AdjustmentIn(BaseModel):
    user_id: uuid.UUID
    label: str = Field(min_length=1, max_length=60)
    amount: int = Field(description="Paise, negative for a deduction such as an advance")


class PayslipOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    name: str
    figures: dict[str, int]
    adjustments: list[dict[str, object]]
    gross: int
    deductions: int
    net: int


class RunOut(BaseModel):
    id: uuid.UUID
    month: str
    status: str
    finalized_at: datetime | None
    total_net: int
    payslips: list[PayslipOut]


class PerformanceRow(BaseModel):
    user_id: uuid.UUID
    name: str
    role: str
    visits: int
    sales: int
    average_bill: int
    tips: int
    rating: float | None
    ratings: int
    hours: float
    late_arrivals: int
