"""Database engine, base class and the per-request unit of work."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from functools import lru_cache
from typing import Annotated, Any

from fastapi import Depends
from sqlalchemy import DateTime, ForeignKey, MetaData, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.config import get_settings

NAMING = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)
    type_annotation_map = {datetime: DateTime(timezone=True), dict[str, Any]: JSONB}


def utcnow() -> datetime:
    return datetime.now(UTC)


def uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(primary_key=True, default=uuid.uuid4)


def created_col() -> Mapped[datetime]:
    return mapped_column(server_default=func.now(), default=utcnow)


def outlet_fk(index: bool = True) -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("outlets.id", ondelete="CASCADE"), index=index)


@lru_cache
def get_engine() -> AsyncEngine:
    return create_async_engine(get_settings().database_url, pool_size=10, max_overflow=10)


@lru_cache
def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(), expire_on_commit=False)


PostCommit = Callable[[], Awaitable[None]]


def after_commit(session: AsyncSession, fn: PostCommit) -> None:
    """Run fn once the surrounding unit of work has committed."""
    session.info.setdefault("post_commit", []).append(fn)


async def run_post_commit(session: AsyncSession) -> None:
    for fn in session.info.pop("post_commit", []):
        await fn()


async def commit(session: AsyncSession) -> None:
    """Commit, then run callbacks queued with after_commit. Use outside the request cycle."""
    await session.commit()
    await run_post_commit(session)


async def get_session() -> AsyncIterator[AsyncSession]:
    """One transaction per request. Commits before the response is sent."""
    async with get_sessionmaker()() as session:
        try:
            yield session
            await session.commit()
        except BaseException:
            await session.rollback()
            raise
    await run_post_commit(session)


SessionDep = Annotated[AsyncSession, Depends(get_session, scope="function")]


async def reset_engine() -> None:
    """Dispose cached engines; used by tests and the CLI."""
    if get_engine.cache_info().currsize:
        await get_engine().dispose()
    get_engine.cache_clear()
    get_sessionmaker.cache_clear()
