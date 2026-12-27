import base64
from datetime import timedelta
from typing import Any

import httpx
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import utcnow
from app.orders.models import OrderItem
from app.printing import escpos
from app.printing.models import PrintJob
from tests.test_orders import API, Headers, Setup, setup_floor


async def agent_headers(
    client: httpx.AsyncClient, owner: Headers, kind: str = "printer_agent"
) -> Headers:
    r = await client.post(
        f"{API}/devices", json={"name": "Counter PC", "kind": kind}, headers=owner
    )
    assert r.status_code == 201, r.text
    return {"X-Device-Token": r.json()["token"]}


async def kitchen_setup(client: httpx.AsyncClient, owner: Headers) -> tuple[Setup, dict[str, Any]]:
    st = await setup_floor(client, owner)
    tandoor = (
        await client.post(
            f"{API}/stations", json={"name": "Tandoor", "printer_name": "tandoor-1"}, headers=owner
        )
    ).json()
    await client.patch(
        f"{API}/menu/items/{st.naan['id']}", json={"station_id": tandoor["id"]}, headers=owner
    )
    return st, tandoor


async def place(client: httpx.AsyncClient, st: Setup, owner: Headers) -> dict[str, Any]:
    r = await client.post(
        f"{API}/orders",
        json={
            "table_id": st.table["id"],
            "note": "Birthday table",
            "items": [
                {"item_id": st.naan["id"], "quantity": 2, "note": "extra crisp"},
                {"item_id": st.dal["id"]},
            ],
        },
        headers=owner,
    )
    assert r.status_code == 201, r.text
    placed: dict[str, Any] = r.json()
    return placed


async def test_accept_prints_one_ticket_per_station(
    client: httpx.AsyncClient, owner: Headers
) -> None:
    st, _ = await kitchen_setup(client, owner)
    await place(client, st, owner)
    jobs = (await client.get(f"{API}/print/jobs", headers=owner)).json()
    assert sorted(j["title"] for j in jobs) == ["KOT #1", "KOT #1 Tandoor"]
    assert {j["printer_name"] for j in jobs} == {None, "tandoor-1"}


async def test_printing_flag_off_makes_no_tickets(
    client: httpx.AsyncClient, owner: Headers
) -> None:
    st, _ = await kitchen_setup(client, owner)
    await client.put(f"{API}/flags/printing", json={"enabled": False}, headers=owner)
    await place(client, st, owner)
    assert (await client.get(f"{API}/print/jobs", headers=owner)).json() == []


async def test_agent_claims_reports_and_retries(
    client: httpx.AsyncClient, owner: Headers, db: AsyncSession
) -> None:
    st, _ = await kitchen_setup(client, owner)
    await place(client, st, owner)
    agent = await agent_headers(client, owner)
    claimed = (await client.get(f"{API}/print/agent/jobs", headers=agent)).json()
    assert len(claimed) == 2
    data = base64.b64decode(claimed[0]["data_base64"])
    assert data.startswith(b"\x1b@") and data.endswith(b"\x1dV\x42\x00")
    assert (await client.get(f"{API}/print/agent/jobs", headers=agent)).json() == []

    done = await client.post(
        f"{API}/print/agent/jobs/{claimed[0]['id']}/result", json={"ok": True}, headers=agent
    )
    assert done.json()["status"] == "done"
    assert (
        await client.post(
            f"{API}/print/agent/jobs/{claimed[0]['id']}/result", json={"ok": True}, headers=agent
        )
    ).status_code == 409

    # three failed attempts end in "failed"
    job_id = claimed[1]["id"]
    for attempt in range(3):
        r = await client.post(
            f"{API}/print/agent/jobs/{job_id}/result",
            json={"ok": False, "error": "paper out"},
            headers=agent,
        )
        if attempt < 2:
            assert r.json()["status"] == "queued"
            again = (await client.get(f"{API}/print/agent/jobs", headers=agent)).json()
            assert [j["id"] for j in again] == [job_id]
    assert r.json()["status"] == "failed"
    retried = await client.post(f"{API}/print/jobs/{job_id}/retry", headers=owner)
    assert retried.json()["status"] == "queued"


async def test_stale_claim_is_requeued(
    client: httpx.AsyncClient, owner: Headers, db: AsyncSession
) -> None:
    st, _ = await kitchen_setup(client, owner)
    await place(client, st, owner)
    agent = await agent_headers(client, owner)
    assert len((await client.get(f"{API}/print/agent/jobs", headers=agent)).json()) == 2
    await db.execute(update(PrintJob).values(claimed_at=utcnow() - timedelta(minutes=5)))
    await db.commit()
    assert len((await client.get(f"{API}/print/agent/jobs", headers=agent)).json()) == 2


async def test_agent_endpoints_need_a_print_agent(
    client: httpx.AsyncClient, owner: Headers
) -> None:
    kds = await agent_headers(client, owner, "kds")
    assert (await client.get(f"{API}/print/agent/jobs", headers=kds)).status_code == 403
    assert (await client.get(f"{API}/print/agent/jobs")).status_code == 401
    assert (await client.get(f"{API}/print/agent/jobs", headers=owner)).status_code == 401


async def test_test_print_and_reprint(client: httpx.AsyncClient, owner: Headers) -> None:
    st, _ = await kitchen_setup(client, owner)
    t = await client.post(f"{API}/print/test", json={}, headers=owner)
    assert t.status_code == 201 and t.json()["kind"] == "test"
    order = await place(client, st, owner)
    again = await client.post(f"{API}/orders/{order['id']}/reprint-kot", headers=owner)
    assert len(again.json()) == 2


async def test_board_tickets_overdue_and_advance(
    client: httpx.AsyncClient, owner: Headers, db: AsyncSession
) -> None:
    st, tandoor = await kitchen_setup(client, owner)
    order = await place(client, st, owner)
    board = (await client.get(f"{API}/kitchen/board", headers=owner)).json()
    assert board["target_minutes"] == 15
    ticket = board["tickets"][0]
    assert ticket["number"] == 1 and ticket["table_number"] == 1
    assert not ticket["overdue"]
    assert {i["station_name"] for i in ticket["items"]} == {"Tandoor", None}

    only = (
        await client.get(
            f"{API}/kitchen/board", params={"station_id": tandoor["id"]}, headers=owner
        )
    ).json()
    assert [len(t["items"]) for t in only["tickets"]] == [1]

    await db.execute(update(OrderItem).values(accepted_at=utcnow() - timedelta(minutes=20)))
    await db.commit()
    late = (await client.get(f"{API}/kitchen/board", headers=owner)).json()
    assert late["tickets"][0]["overdue"] is True

    adv = await client.post(
        f"{API}/kitchen/tickets/{order['id']}/advance",
        json={"to": "preparing", "station_id": tandoor["id"]},
        headers=owner,
    )
    assert adv.status_code == 200
    got = (await client.get(f"{API}/orders/{order['id']}", headers=owner)).json()
    assert {i["name"]: i["status"] for i in got["items"]} == {
        "Butter Naan": "preparing",
        "Dal Makhani": "accepted",
    }
    nothing = await client.post(
        f"{API}/kitchen/tickets/{order['id']}/advance",
        json={"to": "ready", "station_id": st.dal["id"]},
        headers=owner,
    )
    assert nothing.status_code == 409
    await client.post(
        f"{API}/kitchen/tickets/{order['id']}/advance", json={"to": "preparing"}, headers=owner
    )
    ready = await client.post(
        f"{API}/kitchen/tickets/{order['id']}/advance", json={"to": "ready"}, headers=owner
    )
    assert ready.status_code == 200
    stats = (await client.get(f"{API}/kitchen/stats", headers=owner)).json()
    assert sum(s["items_done"] for s in stats) == 2


async def test_board_hides_billed_orders(client: httpx.AsyncClient, owner: Headers) -> None:
    st, _ = await kitchen_setup(client, owner)
    order = await place(client, st, owner)
    bill = await client.post(f"{API}/sessions/{order['session_id']}/bill", headers=owner)
    assert bill.status_code in (200, 201), bill.text
    issued = await client.post(f"{API}/bills/{bill.json()['id']}/issue", headers=owner)
    assert issued.status_code == 200, issued.text
    board = (await client.get(f"{API}/kitchen/board", headers=owner)).json()
    assert board["tickets"] == []


async def test_kitchen_role_can_work_the_board(
    client: httpx.AsyncClient, owner: Headers, make_user: Any, login: Any
) -> None:
    st, _ = await kitchen_setup(client, owner)
    order = await place(client, st, owner)
    cook = await login(await make_user("kitchen"))
    assert (await client.get(f"{API}/kitchen/board", headers=cook)).status_code == 200
    r = await client.post(
        f"{API}/kitchen/tickets/{order['id']}/advance", json={"to": "preparing"}, headers=cook
    )
    assert r.status_code == 200


def test_escpos_render_and_wrapping() -> None:
    kot = escpos.render_kot(
        outlet="Tadka House",
        station="Tandoor",
        table=7,
        number=12,
        when=utcnow(),
        items=[
            {
                "quantity": 2,
                "name": "Butter Naan",
                "variant_name": None,
                "modifiers": [{"name": "Extra cheese"}],
                "note": "crisp",
            }
        ],
        note="Birthday",
    )
    text = kot.decode("cp437", errors="replace")
    for needle in (
        "Table 7",
        "Order #12",
        "2 x Butter Naan",
        "+ Extra cheese",
        "** crisp",
        "Birthday",
    ):
        assert needle in text
    r = escpos.Receipt(width=20)
    r.wrapped("one two three four five six seven")
    body = r.cut()[5:].decode().split("\n")[:2]  # skip the reset header, take the text lines
    assert body == ["one two three four", "five six seven"]
    assert escpos.money(123456) == "Rs 1,234.56"
