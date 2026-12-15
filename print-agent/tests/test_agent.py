import asyncio
import base64
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from rms_print_agent import targets
from rms_print_agent.agent import Agent
from rms_print_agent.config import Config, ConfigError, load, parse_printers

TICKET = b"\x1b@KOT 12\n\x1dVB\x00"


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


class Server:
    """A stand-in for the restaurant API."""

    def __init__(self, jobs: list[dict[str, Any]]) -> None:
        self.jobs = jobs
        self.results: dict[str, dict[str, Any]] = {}
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.method == "GET":
            batch, self.jobs = self.jobs, []
            return httpx.Response(200, json=batch)
        job_id = request.url.path.split("/")[-2]
        self.results[job_id] = json.loads(request.content)
        return httpx.Response(200, json={"id": job_id})


def agent_for(server: Server, config: Config) -> Agent:
    client = httpx.AsyncClient(
        base_url=f"{config.api_url}/api/v1",
        headers={"X-Device-Token": config.token},
        transport=httpx.MockTransport(server.handler),
    )
    return Agent(config, client)


def config(**extra: Any) -> Config:
    base: dict[str, Any] = {"api_url": "http://api.test", "token": "tok", "poll_seconds": 0.01}
    return Config(**(base | extra))


# ---- config ------------------------------------------------------------------------------------


def test_printer_list_is_parsed() -> None:
    assert parse_printers("Kitchen=tcp://10.0.0.5:9100, Bill=usb:/dev/usb/lp0,") == {
        "Kitchen": "tcp://10.0.0.5:9100",
        "Bill": "usb:/dev/usb/lp0",
    }
    assert parse_printers("") == {}
    for bad in ("Kitchen", "=tcp://x:1", "Kitchen="):
        with pytest.raises(ConfigError):
            parse_printers(bad)


def test_load_needs_a_url_and_token_and_picks_a_default() -> None:
    with pytest.raises(ConfigError):
        load({})
    only = load({"RMS_API_URL": "http://h/", "RMS_DEVICE_TOKEN": "t", "RMS_PRINTERS": "A=console:"})
    assert only.api_url == "http://h" and only.default_printer == "A"
    two = load(
        {
            "RMS_API_URL": "http://h",
            "RMS_DEVICE_TOKEN": "t",
            "RMS_PRINTERS": "A=console:,B=console:",
        }
    )
    assert two.default_printer is None
    with pytest.raises(ConfigError):
        load(
            {
                "RMS_API_URL": "http://h",
                "RMS_DEVICE_TOKEN": "t",
                "RMS_PRINTERS": "A=console:",
                "RMS_DEFAULT_PRINTER": "Z",
            }
        )


# ---- targets -----------------------------------------------------------------------------------


async def test_file_and_usb_targets_append(tmp_path: Path) -> None:
    out = tmp_path / "lp0"
    await targets.send(f"usb:{out}", b"one")
    await targets.send(f"file:{out}", b"two")
    assert out.read_bytes() == b"onetwo"


async def test_network_target_sends_raw_bytes() -> None:
    received = bytearray()

    async def take(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        received.extend(await reader.read())
        writer.close()

    server = await asyncio.start_server(take, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with server:
        await targets.send(f"tcp://127.0.0.1:{port}", TICKET)
        await asyncio.sleep(0.05)
    assert bytes(received) == TICKET


async def test_target_errors_are_print_errors() -> None:
    for target in ("tcp://127.0.0.1:1", "tcp://nonsense", "ftp://x", "usb:/no/such/dir/lp0"):
        with pytest.raises(targets.PrintError):
            await targets.send(target, b"x", seconds=0.5)
    await targets.send("console:", b"x")


# ---- the agent ---------------------------------------------------------------------------------


async def test_prints_and_reports_success(tmp_path: Path) -> None:
    out = tmp_path / "kitchen.bin"
    server = Server(
        [{"id": "j1", "kind": "kot", "printer_name": "Kitchen", "data_base64": b64(TICKET)}]
    )
    agent = agent_for(server, config(printers={"Kitchen": f"file:{out}"}))
    assert await agent.run_once() == 1
    assert out.read_bytes() == TICKET
    assert server.results == {"j1": {"ok": True}}
    assert server.requests[0].headers["x-device-token"] == "tok"
    assert server.requests[0].url.params["limit"] == "5"


async def test_job_without_a_printer_uses_the_default(tmp_path: Path) -> None:
    out = tmp_path / "bill.bin"
    server = Server([{"id": "j1", "kind": "bill", "printer_name": None, "data_base64": b64(b"hi")}])
    agent = agent_for(server, config(printers={"Bill": f"file:{out}"}, default_printer="Bill"))
    assert await agent.run_once() == 1
    assert out.read_bytes() == b"hi"


async def test_failures_go_back_to_the_server() -> None:
    server = Server(
        [
            {"id": "a", "kind": "kot", "printer_name": "Ghost", "data_base64": b64(b"x")},
            {"id": "b", "kind": "kot", "printer_name": None, "data_base64": b64(b"x")},
            {"id": "c", "kind": "kot", "printer_name": "Dead", "data_base64": "!!!not base64"},
            {"id": "d", "kind": "kot", "printer_name": "Dead", "data_base64": b64(b"x")},
        ]
    )
    agent = agent_for(server, config(printers={"Dead": "tcp://127.0.0.1:1"}, timeout=0.5))
    assert await agent.run_once() == 0
    assert set(server.results) == {"a", "b", "c", "d"}
    assert all(r["ok"] is False for r in server.results.values())
    assert "'Ghost'" in server.results["a"]["error"]
    assert "no default" in server.results["b"]["error"]
    assert "not reachable" in server.results["d"]["error"]


async def test_one_bad_job_does_not_stop_the_next(tmp_path: Path) -> None:
    out = tmp_path / "k.bin"
    server = Server(
        [
            {"id": "bad", "kind": "kot", "printer_name": "Ghost", "data_base64": b64(b"x")},
            {"id": "good", "kind": "kot", "printer_name": "K", "data_base64": b64(b"ok")},
        ]
    )
    agent = agent_for(server, config(printers={"K": f"file:{out}"}))
    assert await agent.run_once() == 1
    assert server.results["good"] == {"ok": True} and out.read_bytes() == b"ok"


async def test_loop_polls_until_stopped_and_survives_server_errors(tmp_path: Path) -> None:
    out = tmp_path / "k.bin"
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={})
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(503)
        if calls["n"] == 2:
            return httpx.Response(
                200,
                json=[{"id": "j", "kind": "kot", "printer_name": "K", "data_base64": b64(b"x")}],
            )
        return httpx.Response(200, json=[])

    cfg = config(printers={"K": f"file:{out}"})
    client = httpx.AsyncClient(
        base_url="http://api.test/api/v1",
        headers={"X-Device-Token": "tok"},
        transport=httpx.MockTransport(handler),
    )
    agent = Agent(cfg, client)
    task = asyncio.create_task(agent.run())
    for _ in range(200):
        if out.exists() and calls["n"] >= 4:
            break
        await asyncio.sleep(0.01)
    agent.stop.set()
    await asyncio.wait_for(task, 2)
    assert out.read_bytes() == b"x" and calls["n"] >= 4
