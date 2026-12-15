"""Where the bytes go. A target is a short string:

tcp://10.0.0.5:9100   a network printer on the raw port
usb:/dev/usb/lp0      a printer device file (also file:/path for any file or pipe)
console:              log the size and drop the data, for trying things out
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

log = logging.getLogger("rms.agent")


class PrintError(Exception):
    """The printer could not take the job. The message goes back to the server."""


async def send(target: str, data: bytes, seconds: float = 5.0) -> None:
    scheme, _, rest = target.partition(":")
    try:
        if scheme == "tcp":
            await _send_tcp(rest.removeprefix("//"), data, seconds)
        elif scheme in {"usb", "file"}:
            await asyncio.to_thread(_append, Path(rest.removeprefix("//")), data)
        elif scheme == "console":
            log.info("console printer: %d bytes", len(data))
        else:
            raise PrintError(f"Unknown printer target '{target}'")
    except PrintError:
        raise
    except (OSError, TimeoutError) as exc:
        raise PrintError(f"Printer not reachable: {exc}") from exc


async def _send_tcp(address: str, data: bytes, seconds: float) -> None:
    host, _, port = address.rpartition(":")
    if not host or not port.isdigit():
        raise PrintError(f"Bad network printer address '{address}'")
    async with asyncio.timeout(seconds):
        _, writer = await asyncio.open_connection(host, int(port))
        try:
            writer.write(data)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()


def _append(path: Path, data: bytes) -> None:
    with path.open("ab") as handle:
        handle.write(data)
