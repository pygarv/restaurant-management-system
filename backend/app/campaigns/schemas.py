from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, Field


class RuleIn(BaseModel):
    field: str
    op: str
    value: int | str


class PreviewIn(BaseModel):
    rules: list[RuleIn]


class SegmentIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    rules: list[RuleIn]


class SegmentOut(BaseModel):
    id: uuid.UUID
    name: str
    rules: list[dict[str, Any]]
    size: int


class OfferIn(BaseModel):
    code: str = Field(min_length=3, max_length=24, pattern=r"^[A-Za-z0-9 ]+$")
    kind: str
    value: int = Field(gt=0)
    description: str = Field(default="", max_length=200)
    min_bill: int = Field(default=0, ge=0)
    max_discount: int | None = Field(default=None, gt=0)
    valid_from: date | None = None
    valid_till: date | None = None
    max_redemptions: int | None = Field(default=None, gt=0)
    per_customer: int = Field(default=1, ge=1)


class OfferPatch(BaseModel):
    active: bool | None = None
    valid_till: date | None = None
    max_redemptions: int | None = Field(default=None, gt=0)


class OfferOut(OfferIn):
    id: uuid.UUID
    active: bool
    redeemed: int = 0


class OfferSpec(BaseModel):
    kind: str
    value: int
    min_bill: int = 0
    max_discount: int | None = None
    valid_days: int = 14


class CampaignIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    goal: str = Field(default="", max_length=200)
    template: str = "offer"
    message: str = Field(min_length=1, max_length=300)
    rules: list[RuleIn] = []
    offer_id: uuid.UUID | None = None
    offer: OfferSpec | None = None
    send_at: datetime | None = None


class CampaignOut(BaseModel):
    id: uuid.UUID
    name: str
    goal: str
    rationale: str
    source: str
    status: str
    template: str
    message: str
    rules: list[dict[str, Any]]
    offer_spec: dict[str, Any] | None
    offer_id: uuid.UUID | None
    send_at: datetime | None
    audience_size: int
    queued: int
    skipped: int
    created_at: datetime
    launched_at: datetime | None
    stats: dict[str, int] | None = None


class PlanOut(BaseModel):
    drafts: list[CampaignOut]
    rejected: list[dict[str, str]]


class JourneyIn(BaseModel):
    kind: str
    message: str = Field(min_length=1, max_length=300)
    offer_kind: str = "percent"
    offer_value: int = Field(default=1000, gt=0)
    valid_days: int = Field(default=14, ge=1, le=60)
    inactive_days: int = Field(default=45, ge=7, le=365)


class JourneyPatch(BaseModel):
    message: str | None = Field(default=None, min_length=1, max_length=300)
    active: bool | None = None


class JourneyOut(JourneyIn):
    id: uuid.UUID
    active: bool
    approved: bool


class ApplyOfferIn(BaseModel):
    code: str = Field(min_length=1, max_length=24)
