from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.core.schemas import ORM


class PrintJobOut(ORM):
    id: uuid.UUID
    kind: str
    title: str
    printer_name: str | None
    ref_id: uuid.UUID | None
    status: str
    attempts: int
    error: str | None
    created_at: datetime
    printed_at: datetime | None


class AgentJob(BaseModel):
    id: uuid.UUID
    kind: str
    printer_name: str | None
    data_base64: str


class JobResult(BaseModel):
    ok: bool
    error: str | None = Field(default=None, max_length=300)


class TestPrintIn(BaseModel):
    printer_name: str | None = Field(default=None, max_length=80)
