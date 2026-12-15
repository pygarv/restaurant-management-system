"""WebSocket endpoint: authenticated subscription with replay of missed events."""

from __future__ import annotations

import asyncio
import contextlib
from typing import Annotated, Any

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from fastapi.security import HTTPAuthorizationCredentials

from app.core import channels
from app.core.auth import current_guest, current_staff
from app.core.errors import DomainError
from app.core.principals import GuestPrincipal, StaffPrincipal
from app.core.realtime import Subscription, bus, replay
from app.core.security import decode_jwt
from app.db import get_sessionmaker

router = APIRouter(tags=["realtime"])
PING_SECONDS = 25


def _principal(token: str) -> StaffPrincipal | GuestPrincipal:
    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
    claims = decode_jwt(token)
    if claims.get("typ") == "guest":
        return current_guest(creds)
    return current_staff(creds, None)


async def _next_message(sub: Subscription, wait: set[asyncio.Future[Any]]) -> dict[str, Any] | None:
    """Wait for a queued message without losing one if it lands while we give up waiting."""
    get = asyncio.ensure_future(sub.queue.get())
    done, _ = await asyncio.wait(
        {get, *wait}, timeout=PING_SECONDS, return_when=asyncio.FIRST_COMPLETED
    )
    if get not in done:
        get.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await get
    return get.result() if get.done() and not get.cancelled() else None


async def _pump(websocket: WebSocket, sub: Subscription, last: int) -> None:
    """Forward queued messages until the client disconnects. Ping when idle."""
    receive = asyncio.ensure_future(websocket.receive())
    try:
        while True:
            message = await _next_message(sub, {receive})
            if receive.done():
                if receive.result()["type"] == "websocket.disconnect":
                    return
                receive = asyncio.ensure_future(websocket.receive())
            if message is None:
                if not receive.done():
                    await websocket.send_json(
                        {"type": "ping", "channel": "", "id": last, "data": {}}
                    )
                continue
            if message["id"] > last:
                last = message["id"]
                await websocket.send_json(message)
    finally:
        receive.cancel()


@router.websocket("/ws")
async def subscribe(
    websocket: WebSocket,
    token: Annotated[str, Query()],
    channel: Annotated[list[str], Query()],
    after: Annotated[int, Query(ge=0)] = 0,
) -> None:
    """Subscribe to channels. Pass `after` (the last event id seen) to replay what was missed."""
    try:
        principal = _principal(token)
    except DomainError:
        await websocket.close(code=4401)
        return
    wanted = set(channel)
    if not wanted or not all(channels.authorize(principal, c) for c in wanted):
        await websocket.close(code=4403)
        return

    await websocket.accept()
    sub = bus.hub.subscribe(wanted)
    try:
        last = after
        if after:
            async with get_sessionmaker()() as session:
                for message in await replay(session, wanted, after):
                    await websocket.send_json(message)
                    last = max(last, message["id"])
        await websocket.send_json({"type": "ready", "channel": "", "id": last, "data": {}})
        await _pump(websocket, sub, last)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        bus.hub.unsubscribe(sub)
        with contextlib.suppress(RuntimeError):
            await websocket.close()
