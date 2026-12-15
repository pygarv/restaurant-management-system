from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.schemas import ORM

ItemStatus = Literal["placed", "accepted", "preparing", "ready", "served"]
RequestKind = Literal["waiter", "water", "bill", "other"]


class OrderLineIn(BaseModel):
    item_id: uuid.UUID
    variant_id: uuid.UUID | None = None
    quantity: int = Field(default=1, ge=1, le=50)
    modifier_option_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)
    note: str | None = Field(default=None, max_length=200)


class GuestOrderIn(BaseModel):
    items: list[OrderLineIn] = Field(min_length=1, max_length=40)
    note: str | None = Field(default=None, max_length=300)


class StaffOrderIn(GuestOrderIn):
    session_id: uuid.UUID | None = None
    table_id: uuid.UUID | None = None


class CancelIn(BaseModel):
    reason: str = Field(min_length=1, max_length=200)


class ItemStatusIn(BaseModel):
    status: ItemStatus


class OrderItemOut(ORM):
    id: uuid.UUID
    menu_item_id: uuid.UUID | None
    station_id: uuid.UUID | None
    name: str
    variant_name: str | None
    quantity: int
    unit_price: int
    modifiers: list[dict[str, Any]]
    line_total: int
    tax_rate_bp: int
    note: str | None
    status: str
    cancel_reason: str | None
    created_at: datetime
    accepted_at: datetime | None
    ready_at: datetime | None
    served_at: datetime | None


class OrderOut(BaseModel):
    id: uuid.UUID
    number: int
    session_id: uuid.UUID | None
    table_id: uuid.UUID | None
    table_number: int | None
    channel: str
    status: str
    placed_by: str
    note: str | None
    created_at: datetime
    subtotal: int
    items: list[OrderItemOut]


class RequestIn(BaseModel):
    kind: RequestKind
    note: str | None = Field(default=None, max_length=200)


class RequestOut(ORM):
    id: uuid.UUID
    session_id: uuid.UUID
    table_id: uuid.UUID
    kind: str
    note: str | None
    status: str
    created_at: datetime
    resolved_at: datetime | None


class StaffRequestOut(RequestOut):
    table_number: int | None = None


class FeedbackIn(BaseModel):
    rating: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=1000)


class FeedbackOut(ORM):
    id: uuid.UUID
    session_id: uuid.UUID
    waiter_id: uuid.UUID | None
    rating: int
    comment: str | None
    created_at: datetime
