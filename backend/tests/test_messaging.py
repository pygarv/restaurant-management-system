import hashlib
import hmac
import json
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import jobs, worker
from app.config import get_settings
from app.core.models import Outlet
from app.customers import service as customers
from app.db import commit, utcnow
from app.messaging import channels, service
from app.messaging.channels import ConsoleChannel, SendResult, WhatsAppCloudChannel
from app.messaging.models import OutboundMessage
from app.messaging.templates import TEMPLATES, get_template
from tests.test_billing import NET, TAX, open_bill, seated_order
from tests.test_orders import API, Headers, setup_floor

PHONE = "98123 45412"
E164 = "+919812345412"


@pytest.fixture(autouse=True)
def outbox() -> Iterator[ConsoleChannel]:
    channel = ConsoleChannel()
    channels.set_channel(channel)
    yield channel
    channels.set_channel(None)


async def msgs(client: httpx.AsyncClient, h: Headers, **params: str) -> list[dict[str, Any]]:
    r = await client.get(f"{API}/messages", params=params, headers=h)
    assert r.status_code == 200, r.text
    out: list[dict[str, Any]] = r.json()
    return out


async def opted_in(db: AsyncSession, outlet: Outlet, opt_in: bool = True) -> Any:
    customer = await customers.upsert_customer(
        db, outlet.id, PHONE, name="Asha", opt_in=opt_in or None
    )
    await commit(db)
    return customer


# ---- templates ---------------------------------------------------------------------------------


def test_templates_render_and_validate() -> None:
    otp = get_template("otp_code")
    assert otp.render({"code": "123456", "restaurant": "Tadka"}).startswith("123456 is your")
    assert otp.ordered({"restaurant": "T", "code": "9"}) == ["9", "T"]
    from app.core.errors import Unprocessable

    with pytest.raises(Unprocessable):
        otp.render({"code": "1"})
    with pytest.raises(Unprocessable):
        get_template("nope")
    # every template's body uses exactly the variables it declares
    for t in TEMPLATES.values():
        assert all(f"{{{{{i}}}}}" in t.body for i in range(1, len(t.params) + 1)), t.name
        assert f"{{{{{len(t.params) + 1}}}}}" not in t.body, t.name
    assert all("STOP" in t.body for t in TEMPLATES.values() if t.category == "marketing")


# ---- queue -------------------------------------------------------------------------------------


async def test_marketing_needs_consent(
    db: AsyncSession, outlet: Outlet, outbox: ConsoleChannel
) -> None:
    values = {
        "name": "Asha",
        "message": "Flat 10% off.",
        "code": "WELCOME",
        "restaurant": "T",
        "valid_till": "31 Dec",
    }
    no = await opted_in(db, outlet, opt_in=False)
    skipped = await service.enqueue(db, outlet.id, PHONE, "offer", values, customer=no)
    assert skipped.status == "skipped" and skipped.skip_reason == "no_consent" and skipped.cost == 0
    anonymous = await service.enqueue(db, outlet.id, PHONE, "offer", values)
    assert anonymous.skip_reason == "no_consent"
    yes = await opted_in(db, outlet)
    queued = await service.enqueue(db, outlet.id, PHONE, "offer", values, customer=yes)
    assert queued.status == "queued" and queued.cost == 80
    assert await service.send_batch(db) == 1
    assert queued.status == "sent" and queued.provider_id
    assert outbox.outbox[0][0] == E164 and "WELCOME" in outbox.outbox[0][2]
    assert await service.send_batch(db) == 0  # nothing left


async def test_utility_messages_need_no_opt_in(
    db: AsyncSession, outlet: Outlet, outbox: ConsoleChannel
) -> None:
    row = await service.enqueue(
        db, outlet.id, PHONE, "owner_alert", {"restaurant": "T", "text": "Low stock"}
    )
    assert row.status == "queued"
    await service.send_batch(db)
    assert row.status == "sent"


async def test_scheduled_messages_wait(db: AsyncSession, outlet: Outlet) -> None:
    row = await service.enqueue(
        db,
        outlet.id,
        PHONE,
        "owner_alert",
        {"restaurant": "T", "text": "x"},
        when=utcnow() + timedelta(hours=1),
    )
    assert await service.send_batch(db) == 0 and row.status == "queued"


class Flaky:
    def __init__(self, results: list[SendResult]) -> None:
        self.results = results
        self.calls = 0

    async def send(self, to: str, template: Any, values: dict[str, str]) -> SendResult:
        self.calls += 1
        return self.results.pop(0)


async def test_retries_then_gives_up(db: AsyncSession, outlet: Outlet) -> None:
    flaky = Flaky([SendResult(ok=False, error="busy", retry=True)] * 3)
    channels.set_channel(flaky)
    row = await service.enqueue(
        db, outlet.id, PHONE, "owner_alert", {"restaurant": "T", "text": "x"}
    )
    for expected in (1, 2):
        await service.send_batch(db)
        assert row.status == "queued" and row.attempts == expected
        assert row.scheduled_at > utcnow()
        row.scheduled_at = utcnow()  # pretend the wait is over
    await service.send_batch(db)
    assert row.status == "failed" and row.attempts == 3 and row.error == "busy"


async def test_permanent_failure_is_not_retried(db: AsyncSession, outlet: Outlet) -> None:
    channels.set_channel(Flaky([SendResult(ok=False, error="132000: bad template")]))
    row = await service.enqueue(
        db, outlet.id, PHONE, "owner_alert", {"restaurant": "T", "text": "x"}
    )
    await service.send_batch(db)
    assert row.status == "failed" and row.attempts == 1


async def test_send_job_and_worker_schedule(
    db: AsyncSession, outlet: Outlet, outbox: ConsoleChannel
) -> None:
    await service.enqueue(db, outlet.id, PHONE, "owner_alert", {"restaurant": "T", "text": "x"})
    await commit(db)
    assert await jobs.send_pending() == 1
    assert len(outbox.outbox) == 1
    scheduled = {v["task"] for v in worker.celery.conf.beat_schedule.values()}
    assert scheduled <= set(worker.celery.tasks)
    assert {"rms.send_pending", "rms.expire_points"} <= scheduled


# ---- cloud channel -----------------------------------------------------------------------------


@pytest.fixture
def configured(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "whatsapp_token", SecretStr("tok"))
    monkeypatch.setattr(settings, "whatsapp_phone_id", "1234")


async def test_cloud_channel_payload_and_results(configured: None) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"messages": [{"id": "wamid.ABC"}]})

    channel = WhatsAppCloudChannel(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    result = await channel.send(
        E164, get_template("otp_code"), {"code": "123456", "restaurant": "Tadka"}
    )
    assert result == SendResult(ok=True, provider_id="wamid.ABC")
    request = seen[0]
    assert str(request.url) == "https://graph.facebook.com/v21.0/1234/messages"
    assert request.headers["authorization"] == "Bearer tok"
    body = json.loads(request.content)
    assert body["to"] == "919812345412" and body["template"]["name"] == "otp_code"
    parts = body["template"]["components"]
    assert [p["text"] for p in parts[0]["parameters"]] == ["123456", "Tadka"]
    assert parts[1]["type"] == "button"  # the copy-code button


async def test_cloud_channel_errors(configured: None) -> None:
    def respond(status: int, payload: dict[str, Any]) -> WhatsAppCloudChannel:
        return WhatsAppCloudChannel(
            httpx.AsyncClient(
                transport=httpx.MockTransport(lambda r: httpx.Response(status, json=payload))
            )
        )

    tpl, values = get_template("owner_alert"), {"restaurant": "T", "text": "x"}
    bad = await respond(400, {"error": {"code": 132001, "message": "Template missing"}}).send(
        E164, tpl, values
    )
    assert not bad.ok and not bad.retry and "132001" in (bad.error or "")
    limited = await respond(429, {"error": {"code": 4, "message": "Too many"}}).send(
        E164, tpl, values
    )
    assert not limited.ok and limited.retry

    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    down = await WhatsAppCloudChannel(httpx.AsyncClient(transport=httpx.MockTransport(boom))).send(
        E164, tpl, values
    )
    assert not down.ok and down.retry


async def test_cloud_channel_without_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "whatsapp_token", None)
    result = await WhatsAppCloudChannel().send(
        E164, get_template("owner_alert"), {"restaurant": "T", "text": "x"}
    )
    assert not result.ok and "not configured" in (result.error or "")


# ---- webhook -----------------------------------------------------------------------------------


async def test_webhook_verification(client: httpx.AsyncClient) -> None:
    ok = await client.get(
        f"{API}/webhooks/whatsapp",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "dev-verify-token",
            "hub.challenge": "42",
        },
    )
    assert ok.status_code == 200 and ok.text == "42"
    bad = await client.get(
        f"{API}/webhooks/whatsapp",
        params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "42"},
    )
    assert bad.status_code == 403


def status_payload(provider_id: str, state: str, **extra: Any) -> dict[str, Any]:
    return {
        "entry": [
            {"changes": [{"value": {"statuses": [{"id": provider_id, "status": state, **extra}]}}]}
        ]
    }


async def test_delivery_receipts_move_forward_only(
    client: httpx.AsyncClient, owner: Headers, db: AsyncSession, outlet: Outlet
) -> None:
    row = await service.enqueue(
        db, outlet.id, PHONE, "owner_alert", {"restaurant": "T", "text": "x"}
    )
    await service.send_batch(db)
    await commit(db)
    pid = row.provider_id
    assert pid
    for state in ("delivered", "read", "delivered", "sent"):
        r = await client.post(f"{API}/webhooks/whatsapp", json=status_payload(pid, state))
        assert r.status_code == 200
    got = (await msgs(client, owner))[0]
    assert got["status"] == "read" and got["delivered_at"] and got["read_at"]
    unknown = await client.post(f"{API}/webhooks/whatsapp", json=status_payload("nope", "read"))
    assert unknown.status_code == 200


async def test_failed_receipt_records_the_reason(
    client: httpx.AsyncClient, owner: Headers, db: AsyncSession, outlet: Outlet
) -> None:
    row = await service.enqueue(
        db, outlet.id, PHONE, "owner_alert", {"restaurant": "T", "text": "x"}
    )
    await service.send_batch(db)
    await commit(db)
    await client.post(
        f"{API}/webhooks/whatsapp",
        json=status_payload(
            row.provider_id or "", "failed", errors=[{"title": "Not a WhatsApp user"}]
        ),
    )
    got = (await msgs(client, owner))[0]
    assert got["status"] == "failed" and got["error"] == "Not a WhatsApp user"


async def test_signature_is_required_when_a_secret_is_set(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "whatsapp_app_secret", SecretStr("shh"))
    body = json.dumps({"entry": []}).encode()
    assert (await client.post(f"{API}/webhooks/whatsapp", content=body)).status_code == 401
    wrong = await client.post(
        f"{API}/webhooks/whatsapp", content=body, headers={"x-hub-signature-256": "sha256=00"}
    )
    assert wrong.status_code == 401
    good = "sha256=" + hmac.new(b"shh", body, hashlib.sha256).hexdigest()
    ok = await client.post(
        f"{API}/webhooks/whatsapp", content=body, headers={"x-hub-signature-256": good}
    )
    assert ok.status_code == 200


async def test_stop_and_start_replies(
    client: httpx.AsyncClient, owner: Headers, db: AsyncSession, outlet: Outlet
) -> None:
    customer = await opted_in(db, outlet)

    def inbound(text: str, sender: str = "919812345412") -> dict[str, Any]:
        return {
            "entry": [
                {"changes": [{"value": {"messages": [{"from": sender, "text": {"body": text}}]}}]}
            ]
        }

    await client.post(f"{API}/webhooks/whatsapp", json=inbound("hello"))
    await db.refresh(customer)
    assert customer.whatsapp_opt_in is True  # chatter changes nothing
    await client.post(f"{API}/webhooks/whatsapp", json=inbound("  STOP "))
    await db.refresh(customer)
    assert customer.whatsapp_opt_in is False
    await client.post(
        f"{API}/webhooks/whatsapp", json=inbound("stop", "910000000000")
    )  # a stranger
    detail = (await client.get(f"{API}/customers/{customer.id}", headers=owner)).json()
    assert [(c["granted"], c["source"]) for c in detail["consent"]][:2] == [
        (False, "stop_reply"),
        (True, "staff"),
    ]
    await client.post(f"{API}/webhooks/whatsapp", json=inbound("START"))
    await db.refresh(customer)
    assert customer.whatsapp_opt_in is True


# ---- triggers ----------------------------------------------------------------------------------


async def test_otp_is_sent_over_whatsapp(
    client: httpx.AsyncClient, owner: Headers, outbox: ConsoleChannel
) -> None:
    st = await setup_floor(client, owner)
    await client.put(f"{API}/guest/bill/customer", json={"phone": PHONE}, headers=st.guest)
    otp = (await client.post(f"{API}/guest/customer/otp", headers=st.guest)).json()
    assert [(to, name) for to, name, _ in outbox.outbox] == [(E164, "otp_code")]
    assert otp["dev_code"] in outbox.outbox[0][2] and "Tadka House" in outbox.outbox[0][2]
    assert (await msgs(client, owner))[0]["status"] == "sent"


async def test_reservation_confirmation_and_reminder(
    client: httpx.AsyncClient, owner: Headers, outbox: ConsoleChannel
) -> None:
    table = (await client.post(f"{API}/tables/bulk", json={"count": 1}, headers=owner)).json()[0]
    when = (utcnow() + timedelta(hours=1)).isoformat()
    body = {
        "name": "Meera",
        "phone": PHONE,
        "guests": 3,
        "starts_at": when,
        "table_id": table["id"],
    }
    await client.post(f"{API}/reservations", json=body, headers=owner)
    assert [n for _, n, _ in outbox.outbox] == ["reservation_confirmed"]
    assert "table for 3 at Tadka House" in outbox.outbox[0][2]
    assert await jobs.remind_reservations() == 1
    assert await jobs.remind_reservations() == 0  # only once
    await jobs.send_pending()
    assert [n for _, n, _ in outbox.outbox] == ["reservation_confirmed", "reservation_reminder"]
    # a guest request is confirmed later by staff, and that sends the confirmation
    later = (utcnow() + timedelta(days=2)).isoformat()
    guest = await client.post(
        f"{API}/guest/reservations",
        json={
            "outlet_code": "TADKA",
            "name": "Ravi",
            "phone": "9876543210",
            "guests": 2,
            "starts_at": later,
        },
    )
    assert len(outbox.outbox) == 2
    await client.post(
        f"{API}/reservations/{guest.json()['id']}/confirm",
        json={"table_id": table["id"]},
        headers=owner,
    )
    assert (
        outbox.outbox[-1][1] == "reservation_confirmed" and outbox.outbox[-1][0] == "+919876543210"
    )


async def test_thanks_message_after_paid_visit(
    client: httpx.AsyncClient, owner: Headers, db: AsyncSession
) -> None:
    _, order = await seated_order(client, owner)
    bill = await open_bill(client, owner, order)
    await client.put(
        f"{API}/bills/{bill['id']}/customer",
        json={"phone": PHONE, "name": "Asha", "whatsapp_opt_in": True},
        headers=owner,
    )
    await client.post(f"{API}/bills/{bill['id']}/issue", headers=owner)
    await client.post(
        f"{API}/bills/{bill['id']}/payments",
        json={"method": "cash", "amount": NET + TAX},
        headers=owner,
    )
    rows = (
        await db.scalars(select(OutboundMessage).where(OutboundMessage.template == "visit_thanks"))
    ).all()
    assert (
        len(rows) == 1
        and rows[0].status == "queued"
        and rows[0].scheduled_at > utcnow() + timedelta(minutes=25)
    )
    assert rows[0].params["name"] == "Asha"


async def test_no_thanks_without_opt_in(
    client: httpx.AsyncClient, owner: Headers, db: AsyncSession
) -> None:
    _, order = await seated_order(client, owner)
    bill = await open_bill(client, owner, order)
    await client.put(f"{API}/bills/{bill['id']}/customer", json={"phone": PHONE}, headers=owner)
    await client.post(f"{API}/bills/{bill['id']}/issue", headers=owner)
    await client.post(
        f"{API}/bills/{bill['id']}/payments",
        json={"method": "cash", "amount": NET + TAX},
        headers=owner,
    )
    assert (
        await db.scalars(select(OutboundMessage).where(OutboundMessage.template == "visit_thanks"))
    ).all() == []


# ---- staff API ---------------------------------------------------------------------------------


async def test_staff_tools(
    client: httpx.AsyncClient, owner: Headers, waiter: Headers, outbox: ConsoleChannel
) -> None:
    listed = (await client.get(f"{API}/messages/templates", headers=owner)).json()
    assert {t["name"] for t in listed} == set(TEMPLATES)
    assert (await client.get(f"{API}/messages/templates", headers=waiter)).status_code == 403
    sent = await client.post(
        f"{API}/messages/test",
        json={
            "phone": PHONE,
            "template": "owner_alert",
            "params": {"restaurant": "T", "text": "Hi"},
        },
        headers=owner,
    )
    assert sent.status_code == 201 and sent.json()["status"] == "sent"
    bad = await client.post(
        f"{API}/messages/test",
        json={"phone": PHONE, "template": "owner_alert", "params": {}},
        headers=owner,
    )
    assert bad.status_code == 422
    assert (await client.get(f"{API}/messages/stats", headers=owner)).json() == {"sent": 1}
    row = (await msgs(client, owner))[0]
    assert row["to"] == "+91 98••• ••412"
    assert (await client.post(f"{API}/messages/process", headers=owner)).json() == {"attempted": 0}
