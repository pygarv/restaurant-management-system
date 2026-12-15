from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import BigInteger, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, created_col, outlet_fk, utcnow, uuid_pk


class CustomerFeatures(Base):
    """Rolling 90 day figures per customer, rebuilt every night."""

    __tablename__ = "customer_features"

    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("customers.id", ondelete="CASCADE"), primary_key=True
    )
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    visits_90d: Mapped[int] = mapped_column(Integer, default=0)
    spend_90d: Mapped[int] = mapped_column(BigInteger, default=0)  # paise
    avg_bill: Mapped[int] = mapped_column(Integer, default=0)  # paise
    computed_at: Mapped[datetime] = mapped_column(default=utcnow)


class Offer(Base):
    __tablename__ = "offers"
    __table_args__ = (UniqueConstraint("outlet_id", "code", name="uq_offers_code"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    code: Mapped[str] = mapped_column(String(24))
    description: Mapped[str] = mapped_column(String(200), default="")
    kind: Mapped[str] = mapped_column(String(8))  # percent (basis points) or amount (paise)
    value: Mapped[int] = mapped_column(Integer)
    min_bill: Mapped[int] = mapped_column(Integer, default=0)  # paise
    max_discount: Mapped[int | None] = mapped_column(Integer)  # paise, caps a percent offer
    valid_from: Mapped[date | None]
    valid_till: Mapped[date | None]
    max_redemptions: Mapped[int | None] = mapped_column(Integer)
    per_customer: Mapped[int] = mapped_column(Integer, default=1)
    active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = created_col()


class OfferRedemption(Base):
    __tablename__ = "offer_redemptions"
    __table_args__ = (UniqueConstraint("bill_id", "offer_id", name="uq_redemption_bill_offer"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    offer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("offers.id"), index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.id"), index=True)
    bill_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("bills.id", ondelete="CASCADE"))
    amount: Mapped[int] = mapped_column(Integer)  # paise taken off
    paid_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created_col()


class Segment(Base):
    __tablename__ = "segments"

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    name: Mapped[str] = mapped_column(String(80))
    rules: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = created_col()


class Campaign(Base):
    __tablename__ = "campaigns"

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    name: Mapped[str] = mapped_column(String(120))
    goal: Mapped[str] = mapped_column(String(200), default="")
    rationale: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(8), default="manual")  # manual or ai
    # draft, approved, sent, rejected, cancelled
    status: Mapped[str] = mapped_column(String(10), default="draft")
    template: Mapped[str] = mapped_column(String(40), default="offer")
    message: Mapped[str] = mapped_column(String(300))
    rules: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    offer_spec: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # made into an offer at launch
    offer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("offers.id"))
    send_at: Mapped[datetime | None]
    audience_size: Mapped[int] = mapped_column(Integer, default=0)
    queued: Mapped[int] = mapped_column(Integer, default=0)
    skipped: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[uuid.UUID | None]
    approved_by: Mapped[uuid.UUID | None]
    approved_at: Mapped[datetime | None]
    launched_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = created_col()


class Journey(Base):
    """An always-on message: birthday, anniversary or win-back."""

    __tablename__ = "journeys"

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    kind: Mapped[str] = mapped_column(String(12))  # birthday, anniversary, winback
    message: Mapped[str] = mapped_column(String(300))
    offer_kind: Mapped[str] = mapped_column(String(8), default="percent")
    offer_value: Mapped[int] = mapped_column(Integer, default=1000)
    valid_days: Mapped[int] = mapped_column(Integer, default=14)
    inactive_days: Mapped[int] = mapped_column(Integer, default=45)  # winback only
    active: Mapped[bool] = mapped_column(default=False)
    approved_by: Mapped[uuid.UUID | None]
    created_at: Mapped[datetime] = created_col()


class JourneyRun(Base):
    """One row per customer and occasion, so nobody is messaged twice for the same one."""

    __tablename__ = "journey_runs"
    __table_args__ = (
        UniqueConstraint("journey_id", "customer_id", "period", name="uq_journey_run"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    journey_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("journeys.id", ondelete="CASCADE"))
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"))
    period: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = created_col()
