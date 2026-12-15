from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, Field, field_validator


class CustomerOut(BaseModel):
    id: uuid.UUID
    name: str | None
    phone: str
    email: str | None
    birthday: date | None
    anniversary: date | None
    notes: str | None
    tags: list[str]
    whatsapp_opt_in: bool
    points: int
    wallet: int
    tier: str | None
    visits: int
    lifetime_spend: int
    first_visit_at: datetime | None
    last_visit_at: datetime | None
    created_at: datetime


class CustomerPatch(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    email: str | None = Field(default=None, max_length=160)
    birthday: date | None = None
    anniversary: date | None = None
    notes: str | None = Field(default=None, max_length=2000)
    tags: list[str] | None = Field(default=None, max_length=20)


class CustomerIn(BaseModel):
    phone: str = Field(min_length=8, max_length=20)
    name: str | None = Field(default=None, max_length=120)
    whatsapp_opt_in: bool = False


class ConsentIn(BaseModel):
    granted: bool
    source: str = Field(default="staff", max_length=30)


class MergeIn(BaseModel):
    source_id: uuid.UUID
    target_id: uuid.UUID


class PointsAdjustIn(BaseModel):
    delta: int
    reason: str = Field(min_length=1, max_length=200)

    @field_validator("delta")
    @classmethod
    def non_zero(cls, v: int) -> int:
        if v == 0:
            raise ValueError("Must not be zero")
        return v


class WalletTopupIn(BaseModel):
    amount: int = Field(gt=0)
    method: str = Field(pattern=r"^(cash|card|upi|other)$")


class WalletAdjustIn(BaseModel):
    delta: int
    reason: str = Field(min_length=1, max_length=200)

    @field_validator("delta")
    @classmethod
    def non_zero(cls, v: int) -> int:
        if v == 0:
            raise ValueError("Must not be zero")
        return v


class LedgerRow(BaseModel):
    id: int
    delta: int
    balance_after: int
    reason: str
    note: str | None
    created_at: datetime


class ConsentRow(BaseModel):
    granted: bool
    source: str
    created_at: datetime


class CustomerDetail(CustomerOut):
    points_ledger: list[LedgerRow]
    wallet_ledger: list[LedgerRow]
    consent: list[ConsentRow] = []


class BillCustomerIn(CustomerIn):
    pass


class RedeemIn(BaseModel):
    points: int = Field(gt=0)


class WalletPayIn(BaseModel):
    amount: int | None = Field(default=None, gt=0)


class GuestCustomerOut(BaseModel):
    """Balances stay hidden until the guest proves they own the phone."""

    phone: str
    verified: bool
    name: str | None = None
    points: int | None = None
    wallet: int | None = None
    tier: str | None = None
    points_value: int | None = None


class OtpOut(BaseModel):
    sent: bool
    dev_code: str | None = None


class VerifyIn(BaseModel):
    code: str = Field(min_length=4, max_length=8)
