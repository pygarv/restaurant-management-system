"""The polling loop."""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import logging
from typing import Any

import httpx

from rms_print_agent import targets
from rms_print_agent.config import Config

log = logging.getLogger("rms.agent")
MAX_BACKOFF = 30.0


class Agent:
    def __init__(self, config: Config, client: httpx.AsyncClient | None = None) -> None:
        self.config = config
        self.client = client or httpx.AsyncClient(
            base_url=f"{config.api_url}/api/v1",
            headers={"X-Device-Token": config.token},
            timeout=15,
        )
        self.stop = asyncio.Event()

    async def claim(self) -> list[dict[str, Any]]:
        r = await self.client.get("/print/agent/jobs", params={"limit": self.config.batch})
        r.raise_for_status()
        jobs: list[dict[str, Any]] = r.json()
        return jobs

    async def report(self, job_id: str, ok: bool, error: str | None = None) -> None:
        body: dict[str, Any] = {"ok": ok}
        if error:
            body["error"] = error[:300]
        r = await self.client.post(f"/print/agent/jobs/{job_id}/result", json=body)
        r.raise_for_status()

    def target_for(self, printer_name: str | None) -> str:
        name = printer_name or self.config.default_printer
        if name is None:
            raise targets.PrintError("The job names no printer and no default is set")
        target = self.config.printers.get(name)
        if target is None:
            raise targets.PrintError(f"No printer called '{name}' is set up on this agent")
        return target

    async def handle(self, job: dict[str, Any]) -> bool:
        """Print one job and tell the server how it went. Returns True on success."""
        try:
            data = base64.b64decode(job["data_base64"], validate=True)
            await targets.send(self.target_for(job.get("printer_name")), data, self.config.timeout)
        except (targets.PrintError, binascii.Error, KeyError) as exc:
            log.warning("job %s failed: %s", job.get("id"), exc)
            await self.report(job["id"], False, str(exc))
            return False
        await self.report(job["id"], True)
        return True

    async def run_once(self) -> int:
        """One poll. Returns how many jobs were printed."""
        printed = 0
        for job in await self.claim():
            printed += await self.handle(job)
        return printed

    async def run(self) -> None:
        delay = 0.0
        while not self.stop.is_set():
            try:
                busy = await self.run_once()
                delay = 0.0 if busy else self.config.poll_seconds
            except httpx.HTTPError as exc:
                delay = min(max(delay * 2, self.config.poll_seconds), MAX_BACKOFF)
                log.warning("cannot reach the server (%s); retrying in %.0fs", exc, delay)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.stop.wait(), timeout=delay)
        await self.client.aclose()
