from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import BigInteger, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, created_col, outlet_fk, uuid_pk


class Bill(Base):
    __tablename__ = "bills"
    __table_args__ = (
        Index(
            "uq_bills_live_session",
            "session_id",
            unique=True,
            postgresql_where=text("status != 'void'"),
        ),
        UniqueConstraint("outlet_id", "invoice_number", name="uq_bills_invoice_number"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("seating_sessions.id"))
    customer_id: Mapped[uuid.UUID | None]
    status: Mapped[str] = mapped_column(String(8), default="open")  # open, issued, paid, void
    invoice_number: Mapped[str | None] = mapped_column(String(32))
    invoice_seq: Mapped[int | None] = mapped_column(Integer)
    net: Mapped[int] = mapped_column(Integer, default=0)
    discount: Mapped[int] = mapped_column(Integer, default=0)
    service_charge: Mapped[int] = mapped_column(Integer, default=0)
    taxable: Mapped[int] = mapped_column(Integer, default=0)
    cgst: Mapped[int] = mapped_column(Integer, default=0)
    sgst: Mapped[int] = mapped_column(Integer, default=0)
    round_off: Mapped[int] = mapped_column(Integer, default=0)
    total: Mapped[int] = mapped_column(Integer, default=0)
    paid: Mapped[int] = mapped_column(Integer, default=0)  # net of refunds
    tips: Mapped[int] = mapped_column(Integer, default=0)
    seller: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)  # frozen at issue
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_col()
    issued_at: Mapped[datetime | None]
    paid_at: Mapped[datetime | None]
    voided_at: Mapped[datetime | None]
    void_reason: Mapped[str | None] = mapped_column(String(200))


class BillItem(Base):
    __tablename__ = "bill_items"

    id: Mapped[uuid.UUID] = uuid_pk()
    bill_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bills.id", ondelete="CASCADE"), index=True
    )
    order_item_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("order_items.id", ondelete="SET NULL")
    )
    name: Mapped[str] = mapped_column(String(160))
    hsn_code: Mapped[str | None] = mapped_column(String(8))
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[int] = mapped_column(Integer)  # with modifiers, as priced
    gross: Mapped[int] = mapped_column(Integer)
    rate_bp: Mapped[int] = mapped_column(Integer)
    net: Mapped[int] = mapped_column(Integer, default=0)
    discount: Mapped[int] = mapped_column(Integer, default=0)
    service_charge: Mapped[int] = mapped_column(Integer, default=0)
    taxable: Mapped[int] = mapped_column(Integer, default=0)
    cgst: Mapped[int] = mapped_column(Integer, default=0)
    sgst: Mapped[int] = mapped_column(Integer, default=0)
    voided: Mapped[bool] = mapped_column(default=False)
    void_reason: Mapped[str | None] = mapped_column(String(200))


class BillDiscount(Base):
    __tablename__ = "bill_discounts"

    id: Mapped[uuid.UUID] = uuid_pk()
    bill_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bills.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(10), default="manual")  # manual, offer
    mode: Mapped[str] = mapped_column(String(8))  # percent (basis points) or amount (paise)
    value: Mapped[int] = mapped_column(Integer)
    amount: Mapped[int] = mapped_column(Integer, default=0)  # worked out on each recompute
    reason: Mapped[str] = mapped_column(String(200))
    source_ref: Mapped[str | None] = mapped_column(String(60))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = created_col()


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    bill_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("bills.id"), index=True)
    method: Mapped[str] = mapped_column(
        String(10)
    )  # cash, card, upi, online, wallet, points, other
    provider: Mapped[str] = mapped_column(String(20), default="manual")
    provider_ref: Mapped[str | None] = mapped_column(String(80), index=True)
    status: Mapped[str] = mapped_column(String(8), default="success")  # pending, success, failed
    amount: Mapped[int] = mapped_column(Integer)  # against the bill
    tip: Mapped[int] = mapped_column(Integer, default=0)
    refunded: Mapped[int] = mapped_column(Integer, default=0)
    reference: Mapped[str | None] = mapped_column(String(80))
    note: Mapped[str | None] = mapped_column(String(200))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = created_col()
    completed_at: Mapped[datetime | None]


class Refund(Base):
    __tablename__ = "refunds"

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    payment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("payments.id"), index=True)
    amount: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(200))
    provider_ref: Mapped[str | None] = mapped_column(String(80))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = created_col()


class CreditNote(Base):
    __tablename__ = "credit_notes"
    __table_args__ = (UniqueConstraint("outlet_id", "number", name="uq_credit_notes_number"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    bill_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("bills.id"), index=True)
    number: Mapped[str] = mapped_column(String(32))
    amount: Mapped[int] = mapped_column(Integer)
    taxable: Mapped[int] = mapped_column(Integer)
    cgst: Mapped[int] = mapped_column(Integer)
    sgst: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = created_col()


class DayClose(Base):
    __tablename__ = "day_closes"
    __table_args__ = (UniqueConstraint("outlet_id", "day", name="uq_day_closes_outlet_day"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    day: Mapped[date]
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB)
    expected_cash: Mapped[int] = mapped_column(Integer)
    counted_cash: Mapped[int] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(String(300))
    closed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    closed_at: Mapped[datetime] = created_col()
