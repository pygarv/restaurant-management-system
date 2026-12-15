"""Entry point: rms-print-agent"""

from __future__ import annotations

import asyncio
import logging
import signal
import sys

from rms_print_agent.agent import Agent
from rms_print_agent.config import ConfigError, load


async def _serve(agent: Agent) -> None:
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, agent.stop.set)
    await agent.run()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        config = load()
    except ConfigError as exc:
        sys.exit(f"rms-print-agent: {exc}")
    logging.getLogger("rms.agent").info(
        "polling %s for %d printer(s)", config.api_url, len(config.printers)
    )
    asyncio.run(_serve(Agent(config)))


if __name__ == "__main__":
    main()
