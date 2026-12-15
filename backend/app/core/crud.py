"""Small helpers for outlet-scoped lookups."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound


async def get_scoped[M](
    session: AsyncSession, model: type[M], id_: uuid.UUID, outlet_id: uuid.UUID, what: str
) -> M:
    """Fetch a row by id. Rows of another outlet look like missing ones."""
    row = await session.get(model, id_)
    if row is None or getattr(row, "outlet_id", None) != outlet_id:
        raise NotFound(f"{what} not found")
    return row


def apply_patch(row: Any, data: dict[str, Any]) -> None:
    for key, value in data.items():
        setattr(row, key, value)
