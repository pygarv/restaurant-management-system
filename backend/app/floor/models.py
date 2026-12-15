from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, created_col, outlet_fk, utcnow, uuid_pk


class Section(Base):
    __tablename__ = "sections"

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    name: Mapped[str] = mapped_column(String(60))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Table(Base):
    __tablename__ = "tables"
    __table_args__ = (UniqueConstraint("outlet_id", "number", name="uq_tables_outlet_number"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    section_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("sections.id", ondelete="SET NULL")
    )
    number: Mapped[int] = mapped_column(Integer)
    label: Mapped[str | None] = mapped_column(String(30))
    seats: Mapped[int] = mapped_column(Integer, default=4)
    qr_token: Mapped[str] = mapped_column(String(32), unique=True)
    pos_x: Mapped[int | None] = mapped_column(Integer)
    pos_y: Mapped[int | None] = mapped_column(Integer)
    needs_cleaning: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class SeatingSession(Base):
    __tablename__ = "seating_sessions"
    __table_args__ = (Index("ix_seating_sessions_table_status", "table_id", "status"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    table_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tables.id"))
    status: Mapped[str] = mapped_column(String(8), default="open")  # open or closed
    guests: Mapped[int | None] = mapped_column(Integer)
    waiter_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    customer_id: Mapped[uuid.UUID | None]
    source: Mapped[str] = mapped_column(String(8), default="staff")  # qr or staff
    opened_at: Mapped[datetime] = mapped_column(default=utcnow)
    bill_requested_at: Mapped[datetime | None]
    closed_at: Mapped[datetime | None]


class SessionTable(Base):
    """Extra tables joined to a session when parties are merged."""

    __tablename__ = "session_tables"

    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("seating_sessions.id", ondelete="CASCADE"), primary_key=True
    )
    table_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tables.id"), primary_key=True)


class Reservation(Base):
    __tablename__ = "reservations"
    __table_args__ = (Index("ix_reservations_outlet_starts", "outlet_id", "starts_at"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    name: Mapped[str] = mapped_column(String(120))
    phone_enc: Mapped[str] = mapped_column(String(255))
    phone_hash: Mapped[str] = mapped_column(String(64), index=True)
    guests: Mapped[int] = mapped_column(Integer)
    starts_at: Mapped[datetime]
    duration_minutes: Mapped[int] = mapped_column(Integer, default=90)
    table_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tables.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(12), default="confirmed")
    notes: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(8), default="staff")
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("seating_sessions.id", ondelete="SET NULL")
    )
    customer_id: Mapped[uuid.UUID | None]
    reminder_sent_at: Mapped[datetime | None]
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = created_col()


__all__ = ["Reservation", "SeatingSession", "Section", "SessionTable", "Table"]
