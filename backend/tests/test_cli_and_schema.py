import argparse
from typing import Any

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import select
from sqlalchemy.engine import Connection

from app.cli import build_parser, init_outlet
from app.core.models import Role, User
from app.db import Base, get_engine, get_sessionmaker


async def test_migrations_match_models() -> None:
    def diff(sync_conn: Connection) -> list[Any]:
        return list(compare_metadata(MigrationContext.configure(sync_conn), Base.metadata))

    async with get_engine().connect() as conn:
        assert await conn.run_sync(diff) == []


async def test_init_outlet_command_creates_owner() -> None:
    args = build_parser().parse_args(
        [
            "init-outlet",
            "--code",
            "demo",
            "--name",
            "Demo",
            "--owner-email",
            "o@x.com",
            "--owner-password",
            "pw123456",
        ]
    )
    assert isinstance(args, argparse.Namespace)
    await init_outlet(args)
    async with get_sessionmaker()() as session:
        user = await session.scalar(select(User).where(User.email == "o@x.com"))
        assert user is not None
        assert {r.name for r in (await session.scalars(select(Role))).all()} >= {"owner", "waiter"}
