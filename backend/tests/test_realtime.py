import asyncio
import json
import socket
from collections.abc import AsyncIterator

import httpx
import pytest
import uvicorn
import websockets
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core import hooks
from app.core.auth import issue_guest_token
from app.core.models import Outlet
from app.core.realtime import Bus, emit
from app.db import commit
from app.main import app
from tests.conftest import Login, MakeUser

API = "/api/v1"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture
async def server() -> AsyncIterator[str]:
    port = _free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    srv = uvicorn.Server(config)
    task = asyncio.create_task(srv.serve())
    while not srv.started:  # noqa: ASYNC110
        await asyncio.sleep(0.02)
    yield f"ws://127.0.0.1:{port}{API}/ws"
    srv.should_exit = True
    await task


async def _token(client: httpx.AsyncClient, make_user: MakeUser, role: str = "owner") -> str:
    user = await make_user(role)
    r = await client.post(
        f"{API}/auth/login", json={"identifier": user.email, "password": "Passw0rd!"}
    )
    return str(r.json()["access_token"])


async def test_event_reaches_subscriber_after_commit(
    server: str, client: httpx.AsyncClient, make_user: MakeUser, db: AsyncSession, outlet: Outlet
) -> None:
    token = await _token(client, make_user)
    channel = f"outlet:{outlet.id}:kitchen"
    async with websockets.connect(f"{server}?token={token}&channel={channel}") as ws:
        assert json.loads(await ws.recv())["type"] == "ready"
        await emit(db, outlet.id, channel, "ticket.created", {"table": 7})
        await commit(db)
        message = json.loads(await asyncio.wait_for(ws.recv(), 3))
        assert message["type"] == "ticket.created" and message["data"] == {"table": 7}


async def test_event_is_not_published_if_transaction_rolls_back(
    server: str, client: httpx.AsyncClient, make_user: MakeUser, db: AsyncSession, outlet: Outlet
) -> None:
    token = await _token(client, make_user)
    channel = f"outlet:{outlet.id}:kitchen"
    async with websockets.connect(f"{server}?token={token}&channel={channel}") as ws:
        await ws.recv()
        await emit(db, outlet.id, channel, "ghost", {})
        await db.rollback()
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(ws.recv(), 0.4)


async def test_reconnect_replays_missed_events(
    server: str, client: httpx.AsyncClient, make_user: MakeUser, db: AsyncSession, outlet: Outlet
) -> None:
    token = await _token(client, make_user)
    channel = f"outlet:{outlet.id}:kitchen"
    first = await emit(db, outlet.id, channel, "a", {})
    await emit(db, outlet.id, channel, "b", {})
    await emit(db, outlet.id, f"outlet:{outlet.id}:floor", "other", {})
    await db.commit()
    async with websockets.connect(f"{server}?token={token}&channel={channel}&after={first}") as ws:
        replayed = json.loads(await asyncio.wait_for(ws.recv(), 3))
        assert replayed["type"] == "b"
        assert json.loads(await ws.recv())["type"] == "ready"


async def test_channel_authorisation(
    server: str, client: httpx.AsyncClient, make_user: MakeUser, outlet: Outlet
) -> None:
    kitchen_only = await _token(client, make_user, "kitchen")
    for bad in (f"outlet:{outlet.id}:billing", "outlet:not-a-uuid:kitchen", "anything"):
        with pytest.raises(websockets.exceptions.InvalidStatus if False else Exception):
            async with websockets.connect(f"{server}?token={kitchen_only}&channel={bad}") as ws:
                await ws.recv()
    with pytest.raises(Exception):
        async with websockets.connect(f"{server}?token=junk&channel=x") as ws:
            await ws.recv()


async def test_guest_may_only_hear_own_session(server: str, outlet: Outlet) -> None:
    import uuid

    session_id, table_id = uuid.uuid4(), uuid.uuid4()
    token = issue_guest_token(outlet.id, table_id, session_id)
    async with websockets.connect(f"{server}?token={token}&channel=session:{session_id}") as ws:
        assert json.loads(await ws.recv())["type"] == "ready"
    with pytest.raises(Exception):
        async with websockets.connect(
            f"{server}?token={token}&channel=session:{uuid.uuid4()}"
        ) as ws:
            await ws.recv()


async def test_hooks_run_in_order_and_can_be_cleared(db: AsyncSession) -> None:
    seen: list[str] = []

    @hooks.on("demo.event")
    async def first(session: AsyncSession, value: str) -> None:
        seen.append(f"1:{value}")

    @hooks.on("demo.event")
    async def second(session: AsyncSession, value: str) -> None:
        seen.append(f"2:{value}")

    await hooks.fire("demo.event", db, value="x")
    assert seen == ["1:x", "2:x"]
    hooks.clear("demo.event")
    await hooks.fire("demo.event", db, value="y")
    assert seen == ["1:x", "2:x"]


async def test_redis_bus_delivers_between_publishers_and_listeners(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = "redis://localhost:56379/0"
    try:
        import redis.asyncio as aioredis

        probe = aioredis.Redis.from_url(url)
        await probe.ping()
        await probe.aclose()
    except Exception:
        pytest.skip("Redis is not reachable")
    monkeypatch.setattr(get_settings(), "redis_url", url)
    bus = Bus()
    await bus.start()
    sub = bus.hub.subscribe({"c1"})
    await asyncio.sleep(0.2)
    await bus.publish({"id": 1, "channel": "c1", "type": "t", "data": {}})
    got = await asyncio.wait_for(sub.queue.get(), 3)
    assert got["type"] == "t"
    await bus.stop()


async def test_login_helper_is_wired(login: Login, make_user: MakeUser) -> None:
    assert (await login(await make_user()))["Authorization"].startswith("Bearer ")
