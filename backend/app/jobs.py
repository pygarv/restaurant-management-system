"""Background jobs as plain async functions. app.worker runs them on a schedule."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.campaigns import segments
from app.campaigns import service as campaigns
from app.core.models import Outlet
from app.customers import service as customers
from app.db import commit, get_sessionmaker
from app.floor import service as floor
from app.messaging import service as messaging

log = logging.getLogger("rms.jobs")

OutletJob = Callable[[AsyncSession, "Outlet"], Awaitable[int]]


async def for_each_outlet(job: OutletJob) -> int:
    """Run a job once per active outlet, each in its own transaction."""
    total = 0
    async with get_sessionmaker()() as session:
        outlets = list(await session.scalars(select(Outlet).where(Outlet.active.is_(True))))
    for outlet in outlets:
        async with get_sessionmaker()() as session:
            try:
                total += await job(session, outlet)
                await commit(session)
            except Exception:
                log.exception("job failed for outlet %s", outlet.code)
                await session.rollback()
    return total


async def send_pending() -> int:
    async with get_sessionmaker()() as session:
        sent = await messaging.send_batch(session, limit=100)
        await session.commit()
        return sent


async def remind_reservations() -> int:
    return await for_each_outlet(lambda s, o: messaging.queue_reminders(s, o.id))


async def expire_loyalty_points() -> int:
    return await for_each_outlet(lambda s, o: customers.expire_points(s, o.id))


async def sweep_no_shows() -> int:
    return await for_each_outlet(lambda s, o: floor.mark_no_shows(s, o.id))


async def compute_customer_features() -> int:
    return await for_each_outlet(lambda s, o: segments.compute_features(s, o.id))


async def run_journeys() -> int:
    return await for_each_outlet(campaigns.run_journeys_for)


async def launch_due_campaigns() -> int:
    return await for_each_outlet(lambda s, o: campaigns.launch_due(s, o.id))
