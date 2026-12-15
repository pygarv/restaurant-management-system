from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class TemplateOut(BaseModel):
    name: str
    category: str
    body: str
    params: list[str]


class MessageOut(BaseModel):
    id: uuid.UUID
    to: str
    template: str
    category: str
    status: str
    skip_reason: str | None
    error: str | None
    attempts: int
    campaign_id: uuid.UUID | None
    created_at: datetime
    sent_at: datetime | None
    delivered_at: datetime | None
    read_at: datetime | None


class TestMessageIn(BaseModel):
    phone: str = Field(min_length=8, max_length=20)
    template: str
    params: dict[str, str] = Field(default_factory=dict)
