from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import BigInteger, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, created_col, outlet_fk, utcnow, uuid_pk


class Customer(Base):
    __tablename__ = "customers"
    __table_args__ = (UniqueConstraint("outlet_id", "phone_hash", name="uq_customers_phone"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    name: Mapped[str | None] = mapped_column(String(120))
    phone_enc: Mapped[str] = mapped_column(String(255))
    phone_hash: Mapped[str] = mapped_column(String(64))
    email: Mapped[str | None] = mapped_column(String(160))
    birthday: Mapped[date | None]
    anniversary: Mapped[date | None]
    notes: Mapped[str | None] = mapped_column(Text)
    tags: Mapped[list[str]] = mapped_column(JSONB, default=list)
    whatsapp_opt_in: Mapped[bool] = mapped_column(default=False)
    points: Mapped[int] = mapped_column(Integer, default=0)
    wallet: Mapped[int] = mapped_column(Integer, default=0)  # paise
    visits: Mapped[int] = mapped_column(Integer, default=0)
    lifetime_spend: Mapped[int] = mapped_column(BigInteger, default=0)  # paise
    first_visit_at: Mapped[datetime | None]
    last_visit_at: Mapped[datetime | None]
    merged_into: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("customers.id"))
    erased: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = created_col()


class ConsentEvent(Base):
    """Every opt in or out, kept as proof of consent."""

    __tablename__ = "consent_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), index=True
    )
    channel: Mapped[str] = mapped_column(String(12), default="whatsapp")
    granted: Mapped[bool]
    source: Mapped[str] = mapped_column(String(30))  # guest_bill, staff, stop_reply, import
    created_at: Mapped[datetime] = created_col()


class PointsLedger(Base):
    __tablename__ = "points_ledger"
    __table_args__ = (Index("ix_points_ledger_ref", "ref_type", "ref_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), index=True
    )
    delta: Mapped[int] = mapped_column(Integer)
    balance_after: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(
        String(12)
    )  # earn, redeem, restore, expire, adjust, reverse
    ref_type: Mapped[str | None] = mapped_column(String(12))
    ref_id: Mapped[str | None] = mapped_column(String(40))
    remaining: Mapped[int] = mapped_column(Integer, default=0)  # for earn and restore rows
    expires_at: Mapped[datetime | None]
    note: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = created_col()


class WalletLedger(Base):
    __tablename__ = "wallet_ledger"
    __table_args__ = (Index("ix_wallet_ledger_ref", "ref_type", "ref_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), index=True
    )
    delta: Mapped[int] = mapped_column(Integer)  # paise
    balance_after: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(12))  # topup, bonus, spend, refund, adjust
    method: Mapped[str | None] = mapped_column(String(10))  # how a top-up was paid
    ref_type: Mapped[str | None] = mapped_column(String(12))
    ref_id: Mapped[str | None] = mapped_column(String(40))
    note: Mapped[str | None] = mapped_column(String(200))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = created_col()


class PhoneOtp(Base):
    __tablename__ = "phone_otps"

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("seating_sessions.id", ondelete="CASCADE"), index=True
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"))
    code_hash: Mapped[str] = mapped_column(String(64))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    used: Mapped[bool] = mapped_column(default=False)
    expires_at: Mapped[datetime]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class SessionVerification(Base):
    """Proof that this table session controls the customer's phone."""

    __tablename__ = "session_verifications"

    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("seating_sessions.id", ondelete="CASCADE"), primary_key=True
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), primary_key=True
    )
    verified_at: Mapped[datetime] = created_col()


__all__: list[str] = [
    "ConsentEvent",
    "Customer",
    "PhoneOtp",
    "PointsLedger",
    "SessionVerification",
    "WalletLedger",
]
