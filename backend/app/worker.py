"""Celery app. Run with: celery -A app.worker worker -B  (or worker and beat as two processes)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from celery import Celery
from celery.schedules import crontab

from app import jobs
from app.config import get_settings
from app.db import get_engine, get_sessionmaker

settings = get_settings()
celery = Celery("rms", broker=settings.redis_url or "memory://", backend=None)
celery.conf.update(
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    timezone="Asia/Kolkata",
    beat_schedule={
        "send-messages": {"task": "rms.send_pending", "schedule": 30.0},
        "reservation-reminders": {"task": "rms.remind_reservations", "schedule": 600.0},
        "reservation-no-shows": {"task": "rms.sweep_no_shows", "schedule": 300.0},
        "expire-points": {"task": "rms.expire_points", "schedule": crontab(hour=3, minute=30)},
        "customer-features": {
            "task": "rms.customer_features",
            "schedule": crontab(hour=3, minute=45),
        },
        "journeys": {"task": "rms.run_journeys", "schedule": crontab(hour=10, minute=0)},
        "due-campaigns": {"task": "rms.launch_due_campaigns", "schedule": 300.0},
    },
)


def run(job: Callable[[], Awaitable[Any]]) -> Any:
    """Run an async job from a sync Celery task. The engine is rebuilt each time because it is
    bound to the event loop that created it."""

    async def wrapper() -> Any:
        try:
            return await job()
        finally:
            await get_engine().dispose()

    try:
        return asyncio.run(wrapper())
    finally:
        get_sessionmaker.cache_clear()
        get_engine.cache_clear()


@celery.task(name="rms.send_pending")
def send_pending() -> int:
    return int(run(jobs.send_pending))


@celery.task(name="rms.remind_reservations")
def remind_reservations() -> int:
    return int(run(jobs.remind_reservations))


@celery.task(name="rms.sweep_no_shows")
def sweep_no_shows() -> int:
    return int(run(jobs.sweep_no_shows))


@celery.task(name="rms.expire_points")
def expire_points() -> int:
    return int(run(jobs.expire_loyalty_points))


@celery.task(name="rms.customer_features")
def customer_features() -> int:
    return int(run(jobs.compute_customer_features))


@celery.task(name="rms.run_journeys")
def run_journeys() -> int:
    return int(run(jobs.run_journeys))


@celery.task(name="rms.launch_due_campaigns")
def launch_due_campaigns() -> int:
    return int(run(jobs.launch_due_campaigns))
