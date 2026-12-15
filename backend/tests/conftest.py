"""Shared fixtures. Tests run against a real Postgres, migrated with Alembic."""

# ruff: noqa: E402
import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any

import asyncpg
import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession

TEST_URL = os.environ.get(
    "RMS_TEST_DATABASE_URL", "postgresql+asyncpg://rms:rms@localhost:55432/rms_test"
)
os.environ["RMS_DATABASE_URL"] = TEST_URL
os.environ["RMS_ENV"] = "test"
os.environ.pop("RMS_REDIS_URL", None)

from app.core import identity
from app.core.models import Outlet, User
from app.db import Base, get_engine, get_sessionmaker, reset_engine
from app.main import app

BACKEND = Path(__file__).resolve().parent.parent


async def _recreate_database() -> None:
    url = make_url(TEST_URL)
    admin = await asyncpg.connect(
        user=url.username,
        password=url.password,
        host=url.host,
        port=url.port,
        database="postgres",
    )
    try:
        await admin.execute(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)')
        await admin.execute(f'CREATE DATABASE "{url.database}"')
    finally:
        await admin.close()


@pytest.fixture(scope="session", autouse=True)
async def _database() -> AsyncIterator[None]:
    await _recreate_database()
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", TEST_URL)
    await asyncio.to_thread(command.upgrade, cfg, "head")
    yield
    await reset_engine()


@pytest.fixture(autouse=True)
async def _clean() -> AsyncIterator[None]:
    yield
    tables = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    async with get_engine().begin() as conn:
        await conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


@pytest.fixture
async def db() -> AsyncIterator[AsyncSession]:
    async with get_sessionmaker()() as session:
        yield session


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.fixture
async def outlet(db: AsyncSession) -> Outlet:
    await identity.ensure_default_roles(db)
    outlet = await identity.create_outlet(
        db, code="TADKA", name="Tadka House", gstin="07AAACT1234A1Z5"
    )
    outlet.state_code = "07"
    await db.commit()
    return outlet


MakeUser = Callable[..., Awaitable[User]]


@pytest.fixture
def make_user(db: AsyncSession, outlet: Outlet) -> MakeUser:
    async def _make(
        role: str = "owner",
        name: str | None = None,
        password: str | None = "Passw0rd!",
        pin: str | None = None,
        email: str | None = None,
        outlets: list[uuid.UUID] | None = None,
    ) -> User:
        tag = uuid.uuid4().hex[:6]
        user = await identity.create_user(
            db,
            name=name or f"{role} {tag}",
            role=role,
            outlet_ids=outlets or [outlet.id],
            email=email or f"{role}.{tag}@example.com",
            password=password,
            pin=pin,
        )
        await db.commit()
        return user

    return _make


Login = Callable[..., Awaitable[dict[str, str]]]


@pytest.fixture
def login(client: httpx.AsyncClient) -> Login:
    async def _login(
        user: User, password: str = "Passw0rd!", outlet_id: uuid.UUID | None = None
    ) -> dict[str, str]:
        r = await client.post(
            "/api/v1/auth/login", json={"identifier": user.email, "password": password}
        )
        assert r.status_code == 200, r.text
        headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
        if outlet_id:
            headers["X-Outlet-Id"] = str(outlet_id)
        return headers

    return _login


@pytest.fixture
async def owner(make_user: MakeUser, login: Login) -> dict[str, str]:
    return await login(await make_user("owner"))


@pytest.fixture
async def waiter(make_user: MakeUser, login: Login) -> dict[str, str]:
    return await login(await make_user("waiter"))


def ids(items: list[dict[str, Any]]) -> list[str]:
    return [i["id"] for i in items]
