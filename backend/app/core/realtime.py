"""Realtime fan-out. Events are logged for replay, then published after the commit."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import uuid
from collections import defaultdict
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.models import EventLog
from app.db import after_commit

log = logging.getLogger(__name__)
REDIS_CHANNEL = "rms:events"


class Subscription:
    def __init__(self, channels: set[str]) -> None:
        self.channels = channels
        self.queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=500)

    def offer(self, message: dict[str, Any]) -> None:
        try:
            self.queue.put_nowait(message)
        except asyncio.QueueFull:
            log.warning("realtime subscriber is too slow; dropping message %s", message.get("id"))


class Hub:
    """Local subscribers of this process."""

    def __init__(self) -> None:
        self._by_channel: dict[str, set[Subscription]] = defaultdict(set)

    def subscribe(self, channels: set[str]) -> Subscription:
        sub = Subscription(channels)
        for channel in channels:
            self._by_channel[channel].add(sub)
        return sub

    def unsubscribe(self, sub: Subscription) -> None:
        for channel in sub.channels:
            self._by_channel[channel].discard(sub)

    def dispatch(self, message: dict[str, Any]) -> None:
        for sub in list(self._by_channel.get(message["channel"], ())):
            sub.offer(message)


class Bus:
    """Publishes through Redis when it is configured, so every process sees every event."""

    def __init__(self) -> None:
        self.hub = Hub()
        self._pub: Redis | None = None
        self._sub: Redis | None = None
        self._listener: asyncio.Task[None] | None = None

    async def start(self) -> None:
        """Start receiving. Only API processes with WebSocket clients need this."""
        url = get_settings().redis_url
        if url and self._listener is None:
            self._sub = Redis.from_url(url)
            self._listener = asyncio.create_task(self._listen(self._sub))

    async def stop(self) -> None:
        if self._listener:
            self._listener.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._listener
            self._listener = None
        for client in (self._sub, self._pub):
            if client:
                await client.aclose()
        self._sub = self._pub = None

    async def publish(self, message: dict[str, Any]) -> None:
        url = get_settings().redis_url
        if not url:
            self.hub.dispatch(message)
            return
        if self._pub is None:
            self._pub = Redis.from_url(url)
        await self._pub.publish(REDIS_CHANNEL, json.dumps(message))

    async def _listen(self, client: Redis) -> None:
        pubsub = client.pubsub()
        await pubsub.subscribe(REDIS_CHANNEL)
        async for raw in pubsub.listen():
            if raw["type"] == "message":
                with contextlib.suppress(ValueError, KeyError):
                    self.hub.dispatch(json.loads(raw["data"]))


bus = Bus()


async def emit(
    session: AsyncSession,
    outlet_id: uuid.UUID,
    channel: str,
    type_: str,
    data: dict[str, Any],
) -> int:
    """Log an event now and publish it once the transaction commits. Returns the event id."""
    row = EventLog(outlet_id=outlet_id, channel=channel, type=type_, data=data)
    session.add(row)
    await session.flush()
    message = {"id": row.id, "channel": channel, "type": type_, "data": data}

    after_commit(session, lambda: bus.publish(message))
    return row.id


async def replay(
    session: AsyncSession, channels: set[str], after: int, limit: int = 500
) -> list[dict[str, Any]]:
    rows = (
        await session.scalars(
            select(EventLog)
            .where(EventLog.channel.in_(channels), EventLog.id > after)
            .order_by(EventLog.id)
            .limit(limit)
        )
    ).all()
    return [{"id": r.id, "channel": r.channel, "type": r.type, "data": r.data} for r in rows]
