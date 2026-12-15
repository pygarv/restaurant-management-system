"""A small in-process sliding-window limiter for public endpoints.

Per process only. That is enough while each client runs one API process; move the counters
to Redis before scaling out.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from collections.abc import Callable

from fastapi import Request

from app.core.errors import TooManyRequests

_hits: dict[str, deque[float]] = defaultdict(deque)


def reset() -> None:
    _hits.clear()


def limit(name: str, count: int, seconds: int) -> Callable[[Request], None]:
    def check(request: Request) -> None:
        ip = request.client.host if request.client else "unknown"
        key = f"{name}:{ip}"
        now = time.monotonic()
        window = _hits[key]
        while window and window[0] < now - seconds:
            window.popleft()
        if len(window) >= count:
            raise TooManyRequests("Too many requests. Please wait a moment.")
        window.append(now)

    return check
