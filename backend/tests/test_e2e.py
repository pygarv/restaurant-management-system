"""One evening through the public API: seed, guest order, kitchen, bill, loyalty, campaign."""

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app import jobs
from app.campaigns.llm import FakeLLM, set_llm
from app.messaging import channels
from app.messaging.channels import ConsoleChannel
from app.seed import seed_demo
from tests.test_orders import API, Headers


@pytest.fixture
def outbox() -> ConsoleChannel:
    channel = ConsoleChannel()
    channels.set_channel(channel)
    return channel


async def test_demo_seed_fills_a_working_restaurant(
    client: httpx.AsyncClient, owner: Headers
) -> None:
    report = await seed_demo(client, owner, staff_password="Private@5678")
    assert report["menu items"] >= 40 and report["tables"] == 14 and report["staff"] == 6
    assert report["customers"] == 12 and report["paid bills"] == 8
    with pytest.raises(RuntimeError, match="already has a menu"):
        await seed_demo(client, owner)

    dash = (await client.get(f"{API}/reports/dashboard", headers=owner)).json()
    assert dash["bills"] == 8 and dash["live_orders"] >= 1 and dash["sales"] > 0
    stock = (await client.get(f"{API}/ingredients", headers=owner)).json()
    assert len(stock) == 23 and min(float(s["stock"]) for s in stock) >= 0
    assert len((await client.get(f"{API}/staff", headers=owner)).json()) == 7  # six plus the owner
    reservations = (await client.get(f"{API}/reservations", headers=owner)).json()
    assert len(reservations) == 2

    # Staff get the password passed in, not the documented demo one.
    login = {"identifier": "priya@tadkahouse.example"}
    ok = await client.post(f"{API}/auth/login", json={**login, "password": "Private@5678"})
    assert ok.status_code == 200
    old = await client.post(f"{API}/auth/login", json={**login, "password": "Demo@1234"})
    assert old.status_code == 401


async def test_an_evening_from_qr_scan_to_campaign(
    client: httpx.AsyncClient, owner: Headers, db: AsyncSession, outbox: ConsoleChannel
) -> None:
    await client.put(f"{API}/settings/campaigns.quiet_start_hour", json={"value": 0}, headers=owner)
    await client.put(f"{API}/settings/campaigns.quiet_end_hour", json={"value": 0}, headers=owner)
    await seed_demo(client, owner)

    # a guest scans the QR code on a table nobody is using and orders from the menu
    tables = (await client.get(f"{API}/tables", headers=owner)).json()
    free = next(t for t in tables if not t.get("session_id") and t["number"] == 14)
    joined = (await client.post(f"{API}/guest/session", json={"qr_token": free["qr_token"]})).json()
    guest = {"Authorization": f"Bearer {joined['token']}"}
    menu = (await client.get(f"{API}/guest/menu", headers=guest)).json()
    items = [i for c in menu for i in c["items"]]
    naan = next(i for i in items if i["name"] == "Butter Naan")
    paneer = next(i for i in items if i["name"] == "Paneer Butter Masala")
    placed = await client.post(
        f"{API}/guest/orders",
        json={
            "items": [
                {"item_id": paneer["id"], "quantity": 2},
                {"item_id": naan["id"], "quantity": 4},
            ]
        },
        headers=guest,
    )
    assert placed.status_code == 201, placed.text
    order = placed.json()
    assert order["status"] == "accepted"  # auto-accept is on by default

    # the kitchen sees the tickets and sends them out
    board = (await client.get(f"{API}/kitchen/board", headers=owner)).json()
    assert board
    for status in ("preparing", "ready", "served"):
        for line in order["items"]:
            r = await client.post(
                f"{API}/order-items/{line['id']}/status", json={"status": status}, headers=owner
            )
            assert r.status_code == 200, r.text

    # at billing the guest gives a phone number, verifies it and uses an offer code
    phone = "98123 45412"
    await client.put(
        f"{API}/guest/bill/customer",
        json={"phone": phone, "name": "Rhea", "whatsapp_opt_in": True},
        headers=guest,
    )
    otp = (await client.post(f"{API}/guest/customer/otp", headers=guest)).json()
    assert (
        await client.post(
            f"{API}/guest/customer/verify", json={"code": otp["dev_code"]}, headers=guest
        )
    ).status_code == 200
    assert [n for _, n, _ in outbox.outbox if n == "otp_code"] == ["otp_code"]
    session_id = order["session_id"]
    bill = (await client.post(f"{API}/sessions/{session_id}/bill", headers=owner)).json()
    applied = await client.post(
        f"{API}/guest/bill/offer", json={"code": "WELCOME10"}, headers=guest
    )
    assert applied.status_code == 201, applied.text
    assert applied.json()["discount"] > 0

    # the waiter issues the bill, the guest pays online in the sandbox
    await client.post(f"{API}/bills/{bill['id']}/issue", headers=owner)
    pay = (await client.post(f"{API}/guest/bill/pay", json={}, headers=guest)).json()
    done = await client.post(f"{API}/guest/payments/{pay['payment_id']}/sandbox-pay", headers=guest)
    assert done.json()["status"] == "success"
    final = (await client.get(f"{API}/bills/{bill['id']}", headers=owner)).json()
    assert final["status"] == "paid"
    pdf = await client.get(f"{API}/bills/{bill['id']}/invoice.pdf", headers=owner)
    assert pdf.content.startswith(b"%PDF")

    # loyalty points were earned and a thank-you is queued for later
    lookup = (
        await client.get(f"{API}/customers/lookup", params={"phone": phone}, headers=owner)
    ).json()
    assert lookup["points"] > 0 and lookup["visits"] == 1
    thanks = (
        await client.get(f"{API}/messages", params={"status": "queued"}, headers=owner)
    ).json()
    assert any(m["template"] == "visit_thanks" for m in thanks)

    # the planner proposes a win-back for lapsed guests; the owner approves and it goes out
    set_llm(
        FakeLLM(
            {
                "campaigns": [
                    {
                        "name": "Come back",
                        "template": "winback",
                        "message": "It has been a while. Your table is waiting.",
                        "segment": [{"field": "days_since_last_visit", "op": "gte", "value": 40}],
                        "offer": {"kind": "percent", "value": 15, "valid_days": 14},
                    }
                ]
            }
        )
    )
    try:
        plan = (await client.post(f"{API}/campaigns/plan", headers=owner)).json()
    finally:
        set_llm(None)
    (draft,) = plan["drafts"]
    assert draft["audience_size"] == 5  # the guests not seen for 40 days
    sent = (await client.post(f"{API}/campaigns/{draft['id']}/approve", headers=owner)).json()
    assert sent["status"] == "sent" and sent["queued"] == draft["audience_size"]
    assert await jobs.send_pending() >= sent["queued"]
    winbacks = [t for _, n, t in outbox.outbox if n == "winback"]
    assert len(winbacks) == sent["queued"] and all("Come back" not in t for t in winbacks)

    # the numbers show up in the reports
    sales = (await client.get(f"{API}/reports/sales", headers=owner)).json()
    assert sales[0]["bills"] == 9
    csv = await client.get(f"{API}/reports/items", params={"format": "csv"}, headers=owner)
    assert "Paneer Butter Masala" in csv.text
