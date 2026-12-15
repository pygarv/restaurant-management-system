from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.core.schemas import ORM

Method = Literal["cash", "card", "upi", "other"]


class BillItemOut(ORM):
    id: uuid.UUID
    name: str
    quantity: int
    unit_price: int
    gross: int
    rate_bp: int
    net: int
    discount: int
    service_charge: int
    taxable: int
    cgst: int
    sgst: int
    voided: bool
    void_reason: str | None


class DiscountOut(ORM):
    id: uuid.UUID
    kind: str
    mode: str
    value: int
    amount: int
    reason: str


class PaymentOut(ORM):
    id: uuid.UUID
    method: str
    provider: str
    status: str
    amount: int
    tip: int
    refunded: int
    reference: str | None
    created_at: datetime


class BillOut(BaseModel):
    id: uuid.UUID
    session_id: uuid.UUID
    table_number: int | None
    status: str
    invoice_number: str | None
    customer_id: uuid.UUID | None
    net: int
    discount: int
    service_charge: int
    taxable: int
    cgst: int
    sgst: int
    round_off: int
    total: int
    paid: int
    balance: int
    tips: int
    created_at: datetime
    issued_at: datetime | None
    paid_at: datetime | None
    void_reason: str | None
    items: list[BillItemOut]
    discounts: list[DiscountOut]
    payments: list[PaymentOut]


class BillRow(BaseModel):
    id: uuid.UUID
    status: str
    invoice_number: str | None
    table_number: int | None
    total: int
    paid: int
    created_at: datetime


class DiscountIn(BaseModel):
    mode: Literal["percent", "amount"]
    value: int = Field(gt=0, description="Basis points for percent, paise for amount")
    reason: str = Field(min_length=1, max_length=200)


class VoidIn(BaseModel):
    reason: str = Field(min_length=1, max_length=200)


class PaymentIn(BaseModel):
    method: Method
    amount: int = Field(gt=0)
    tip: int = Field(default=0, ge=0)
    reference: str | None = Field(default=None, max_length=80)


class RefundIn(BaseModel):
    amount: int = Field(gt=0)
    reason: str = Field(min_length=1, max_length=200)


class SplitIn(BaseModel):
    groups: list[list[uuid.UUID]] = Field(min_length=1, max_length=20)


class SplitOut(BaseModel):
    amounts: list[int]
    shared: int


class EqualSplitOut(BaseModel):
    amounts: list[int]


class OnlinePayIn(BaseModel):
    amount: int | None = Field(default=None, gt=0, description="Defaults to the full balance")
    tip: int = Field(default=0, ge=0)


class OnlinePayOut(BaseModel):
    payment_id: uuid.UUID
    provider: str
    checkout_url: str | None
    amount: int
    tip: int


class DayCloseIn(BaseModel):
    counted_cash: int = Field(ge=0)
    note: str | None = Field(default=None, max_length=300)
    force: bool = False


class DaySummary(BaseModel):
    day: date
    bills_paid: int
    gross: int
    discount: int
    service_charge: int
    taxable: int
    cgst: int
    sgst: int
    round_off: int
    by_method: dict[str, int]
    refunds: int
    tips: int
    expected_cash: int
    unsettled_bills: int
    open_sessions: int
    closed: bool
    counted_cash: int | None = None
    variance: int | None = None
