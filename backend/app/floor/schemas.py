from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field

from app.core.schemas import ORM

ReservationStatus = Literal["requested", "confirmed", "seated", "cancelled", "no_show"]
TableState = Literal["free", "occupied", "reserved", "cleaning"]


class SectionIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    sort_order: int = 0


class SectionPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    sort_order: int | None = None
    active: bool | None = None


class SectionOut(ORM):
    id: uuid.UUID
    name: str
    sort_order: int
    active: bool


class TableIn(BaseModel):
    number: int = Field(ge=1, le=9999)
    label: str | None = Field(default=None, max_length=30)
    seats: int = Field(default=4, ge=1, le=50)
    section_id: uuid.UUID | None = None
    pos_x: int | None = None
    pos_y: int | None = None


class TableBulkIn(BaseModel):
    count: int = Field(ge=1, le=100)
    seats: int = Field(default=4, ge=1, le=50)
    section_id: uuid.UUID | None = None
    start_number: int | None = Field(default=None, ge=1)


class TablePatch(BaseModel):
    number: int | None = Field(default=None, ge=1, le=9999)
    label: str | None = Field(default=None, max_length=30)
    seats: int | None = Field(default=None, ge=1, le=50)
    section_id: uuid.UUID | None = None
    pos_x: int | None = None
    pos_y: int | None = None
    active: bool | None = None


class TableOut(ORM):
    id: uuid.UUID
    section_id: uuid.UUID | None
    number: int
    label: str | None
    seats: int
    qr_token: str
    pos_x: int | None
    pos_y: int | None
    needs_cleaning: bool
    active: bool


class SeatIn(BaseModel):
    guests: int | None = Field(default=None, ge=1, le=100)
    waiter_id: uuid.UUID | None = None


class SessionPatch(BaseModel):
    guests: int | None = Field(default=None, ge=1, le=100)
    waiter_id: uuid.UUID | None = None


class MoveIn(BaseModel):
    table_id: uuid.UUID


class MergeIn(BaseModel):
    table_ids: list[uuid.UUID] = Field(min_length=1, max_length=10)


class SessionOut(ORM):
    id: uuid.UUID
    table_id: uuid.UUID
    table_ids: list[uuid.UUID] = []
    status: str
    guests: int | None
    waiter_id: uuid.UUID | None
    customer_id: uuid.UUID | None
    source: str
    opened_at: datetime
    bill_requested_at: datetime | None
    closed_at: datetime | None


class UpcomingReservation(BaseModel):
    id: uuid.UUID
    name: str
    guests: int
    starts_at: datetime


class FloorTable(BaseModel):
    table: TableOut
    state: TableState
    session: SessionOut | None = None
    reservation: UpcomingReservation | None = None


class FloorOut(BaseModel):
    sections: list[SectionOut]
    tables: list[FloorTable]


class ReservationIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    phone: str = Field(min_length=8, max_length=20)
    guests: int = Field(ge=1, le=100)
    starts_at: AwareDatetime
    duration_minutes: int = Field(default=90, ge=15, le=480)
    table_id: uuid.UUID | None = None
    notes: str | None = Field(default=None, max_length=500)


class ReservationPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    phone: str | None = Field(default=None, min_length=8, max_length=20)
    guests: int | None = Field(default=None, ge=1, le=100)
    starts_at: AwareDatetime | None = None
    duration_minutes: int | None = Field(default=None, ge=15, le=480)
    table_id: uuid.UUID | None = None
    notes: str | None = Field(default=None, max_length=500)


class GuestReservationIn(ReservationIn):
    outlet_code: str = Field(min_length=1, max_length=16)
    table_id: None = None


class ReservationOut(BaseModel):
    id: uuid.UUID
    name: str
    phone: str
    guests: int
    starts_at: datetime
    duration_minutes: int
    table_id: uuid.UUID | None
    status: str
    notes: str | None
    source: str
    session_id: uuid.UUID | None


class GuestReservationOut(BaseModel):
    id: uuid.UUID
    status: str
    starts_at: datetime


class GuestSessionIn(BaseModel):
    qr_token: str = Field(min_length=8, max_length=32)


class GuestOutletOut(BaseModel):
    code: str
    name: str


class GuestTableOut(BaseModel):
    id: uuid.UUID
    number: int
    label: str | None


class GuestSessionOut(BaseModel):
    token: str
    session_id: uuid.UUID
    outlet: GuestOutletOut
    table: GuestTableOut


class ConfirmIn(BaseModel):
    table_id: uuid.UUID | None = None


class ReservationSeatIn(BaseModel):
    waiter_id: uuid.UUID | None = None
