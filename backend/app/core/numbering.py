"""Gap-free per-outlet counters, for invoice and order numbers."""

from __future__ import annotations

import uuid

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.models import OutletCounter


async def next_number(session: AsyncSession, outlet_id: uuid.UUID, key: str) -> int:
    """Atomically increment and return the counter. Row locks serialise concurrent callers."""
    insert_stmt = insert(OutletCounter).values(outlet_id=outlet_id, key=key, value=1)
    upsert = insert_stmt.on_conflict_do_update(
        index_elements=["outlet_id", "key"], set_={"value": OutletCounter.value + 1}
    ).returning(OutletCounter.value)
    return int((await session.execute(upsert)).scalar_one())
