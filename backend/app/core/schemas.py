"""Schemas shared across modules."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page[T](BaseModel):
    items: list[T]
    total: int


class OutletOut(ORM):
    id: uuid.UUID
    code: str
    name: str
    legal_name: str | None
    gstin: str | None
    address: str | None
    state_code: str | None
    timezone: str
    active: bool


class UserOut(ORM):
    id: uuid.UUID
    name: str
    email: str | None
    phone: str | None
    active: bool
    last_login_at: datetime | None


class RoleOut(ORM):
    id: uuid.UUID
    name: str
    description: str | None
    permissions: list[str]
    system: bool
