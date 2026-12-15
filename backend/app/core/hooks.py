"""In-process hooks. A module fires a named event; other modules that care register handlers.

Handlers run inside the caller's transaction, so a failure rolls the whole action back.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

Handler = Callable[..., Awaitable[None]]

_handlers: dict[str, list[Handler]] = defaultdict(list)


def on(name: str) -> Callable[[Handler], Handler]:
    def register(fn: Handler) -> Handler:
        _handlers[name].append(fn)
        return fn

    return register


async def fire(name: str, session: AsyncSession, **payload: Any) -> None:
    for handler in list(_handlers.get(name, [])):
        await handler(session, **payload)


_providers: dict[str, list[Callable[..., Awaitable[Any]]]] = defaultdict(list)


def provide(name: str) -> Callable[[Callable[..., Awaitable[Any]]], Callable[..., Awaitable[Any]]]:
    """Register a function that answers a question another module asks."""

    def register(fn: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
        _providers[name].append(fn)
        return fn

    return register


async def collect(name: str, session: AsyncSession, **payload: Any) -> list[Any]:
    return [await fn(session, **payload) for fn in list(_providers.get(name, []))]


def clear(name: str) -> None:
    """Test helper: drop the handlers and providers of one event."""
    _handlers.pop(name, None)
    _providers.pop(name, None)
