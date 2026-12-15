from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Index, Integer, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, created_col, outlet_fk, uuid_pk


class PrintJob(Base):
    __tablename__ = "print_jobs"
    __table_args__ = (Index("ix_print_jobs_outlet_status", "outlet_id", "status", "created_at"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    kind: Mapped[str] = mapped_column(String(12))  # kot, bill, test
    title: Mapped[str] = mapped_column(String(80))
    printer_name: Mapped[str | None] = mapped_column(String(80))
    ref_id: Mapped[uuid.UUID | None]
    payload: Mapped[bytes] = mapped_column(LargeBinary)
    status: Mapped[str] = mapped_column(String(10), default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = created_col()
    claimed_at: Mapped[datetime | None]
    printed_at: Mapped[datetime | None]
