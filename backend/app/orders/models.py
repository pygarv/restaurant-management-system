from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, created_col, outlet_fk, utcnow, uuid_pk

ITEM_STATUSES = ("placed", "accepted", "preparing", "ready", "served", "cancelled")
ORDER_STATUSES = (
    "placed",
    "accepted",
    "preparing",
    "ready",
    "served",
    "billed",
    "paid",
    "cancelled",
)


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("outlet_id", "number", name="uq_orders_outlet_number"),
        Index("ix_orders_outlet_status", "outlet_id", "status"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    number: Mapped[int] = mapped_column(Integer)
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("seating_sessions.id", ondelete="SET NULL"), index=True
    )
    table_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tables.id", ondelete="SET NULL"))
    channel: Mapped[str] = mapped_column(String(12), default="dine_in")
    status: Mapped[str] = mapped_column(String(12), default="placed")
    placed_by: Mapped[str] = mapped_column(String(8), default="staff")  # guest or staff
    staff_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    customer_id: Mapped[uuid.UUID | None]
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_col()
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (Index("ix_order_items_outlet_status", "outlet_id", "status"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), index=True
    )
    menu_item_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("menu_items.id", ondelete="SET NULL")
    )
    variant_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("item_variants.id", ondelete="SET NULL")
    )
    station_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("stations.id", ondelete="SET NULL")
    )
    name: Mapped[str] = mapped_column(String(120))  # snapshot
    variant_name: Mapped[str | None] = mapped_column(String(60))
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[int] = mapped_column(Integer)  # paise, variant or rule price
    modifiers: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    modifiers_total: Mapped[int] = mapped_column(Integer, default=0)  # per unit
    line_total: Mapped[int] = mapped_column(Integer)
    tax_rate_bp: Mapped[int] = mapped_column(Integer, default=0)
    hsn_code: Mapped[str | None] = mapped_column(String(8))
    note: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(12), default="placed")
    cancel_reason: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = created_col()
    accepted_at: Mapped[datetime | None]
    preparing_at: Mapped[datetime | None]
    ready_at: Mapped[datetime | None]
    served_at: Mapped[datetime | None]
    cancelled_at: Mapped[datetime | None]


class OrderEvent(Base):
    """Who did what to an order, in order. Never edited."""

    __tablename__ = "order_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), index=True
    )
    item_id: Mapped[uuid.UUID | None]
    type: Mapped[str] = mapped_column(String(32))
    actor: Mapped[str] = mapped_column(String(60))
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = created_col()


class GuestRequest(Base):
    __tablename__ = "guest_requests"
    __table_args__ = (Index("ix_guest_requests_outlet_status", "outlet_id", "status"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("seating_sessions.id", ondelete="CASCADE"), index=True
    )
    table_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tables.id"))
    kind: Mapped[str] = mapped_column(String(10))  # waiter, water, bill, other
    note: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(8), default="open")
    created_at: Mapped[datetime] = created_col()
    resolved_at: Mapped[datetime | None]
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )


class Feedback(Base):
    __tablename__ = "feedback"

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("seating_sessions.id", ondelete="CASCADE"), unique=True
    )
    waiter_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    rating: Mapped[int] = mapped_column(Integer)
    comment: Mapped[str | None] = mapped_column(String(1000))
    created_at: Mapped[datetime] = created_col()
