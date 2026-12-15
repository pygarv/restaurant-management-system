from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.orders.schemas import OrderItemOut


class TicketItem(OrderItemOut):
    station_name: str | None = None


class Ticket(BaseModel):
    order_id: uuid.UUID
    number: int
    table_number: int | None
    note: str | None
    accepted_at: datetime
    age_minutes: int
    overdue: bool
    items: list[TicketItem]


class Board(BaseModel):
    target_minutes: int
    tickets: list[Ticket]


class AdvanceIn(BaseModel):
    to: Literal["preparing", "ready"]
    station_id: uuid.UUID | None = None


class StationStat(BaseModel):
    station_id: uuid.UUID | None
    station_name: str | None
    items_done: int
    avg_prep_minutes: float | None
