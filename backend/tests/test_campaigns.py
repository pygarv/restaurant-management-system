import json
import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import jobs
from app.campaigns import offers, planner, segments, service
from app.campaigns.llm import FakeLLM, OpenAICompatible, set_llm
from app.campaigns.models import Campaign, CustomerFeatures, Offer
from app.config import get_settings
from app.core.errors import Unprocessable
from app.core.models import Outlet
from app.customers import service as customers
from app.customers.models import Customer
from app.db import commit, utcnow
from app.messaging import channels
from app.messaging.channels import ConsoleChannel
from app.messaging.models import OutboundMessage
from tests.test_billing import NET, TAX, open_bill, seated_order
from tests.test_customers import attach
from tests.test_orders import API, Headers


@pytest.fixture(autouse=True)
def outbox() -> Iterator[ConsoleChannel]:
    channel = ConsoleChannel()
    channels.set_channel(channel)
    yield channel
    channels.set_channel(None)
    set_llm(None)


async def setting(client: httpx.AsyncClient, h: Headers, key: str, value: Any) -> None:
    r = await client.put(f"{API}/settings/{key}", json={"value": value}, headers=h)
    assert r.status_code == 200, r.text


@pytest.fixture
async def open_hours(client: httpx.AsyncClient, owner: Headers) -> None:
    """Quiet hours would delay sends depending on when the test runs."""
    await setting(client, owner, "campaigns.quiet_start_hour", 0)
    await setting(client, owner, "campaigns.quiet_end_hour", 0)


async def person(
    db: AsyncSession,
    outlet: Outlet,
    n: int,
    *,
    opt_in: bool = True,
    visited_days_ago: int | None = None,
    visits: int = 0,
    **fields: Any,
) -> Customer:
    c = await customers.upsert_customer(
        db, outlet.id, f"90000 000{n:02d}", name=f"Guest{n}", opt_in=opt_in or None
    )
    c.visits = visits
    if visited_days_ago is not None:
        c.last_visit_at = utcnow() - timedelta(days=visited_days_ago)
        c.first_visit_at = c.last_visit_at - timedelta(days=100)
    for key, value in fields.items():
        setattr(c, key, value)
    await commit(db)
    return c


def rule(field: str, op: str, value: int | str) -> dict[str, Any]:
    return {"field": field, "op": op, "value": value}


async def names(db: AsyncSession, outlet: Outlet, *rules: dict[str, Any]) -> list[str]:
    return sorted(c.name or "" for c in await segments.audience(db, outlet.id, list(rules)))


# ---- segments ----------------------------------------------------------------------------------


def test_rules_are_validated() -> None:
    assert segments.check_rules([rule("visits", "gte", 3)])[0].field == "visits"
    for bad in (
        [rule("nope", "eq", 1)],
        [rule("visits", "like", 1)],
        [rule("visits", "gte", "many")],
        [rule("tag", "gte", 1)],
        [rule("tag", "has", "")],
        [rule("visits", "gte", 1)] * 7,
    ):
        with pytest.raises(Unprocessable):
            segments.check_rules(bad)


async def test_segments_pick_the_right_people(db: AsyncSession, outlet: Outlet) -> None:
    today = utcnow().date()
    soon = today + timedelta(days=3)
    await person(
        db, outlet, 1, visited_days_ago=40, visits=5, tags=["vip"], birthday=soon.replace(year=1990)
    )
    await person(db, outlet, 2, visited_days_ago=5, visits=1)
    await person(db, outlet, 3, opt_in=False, visited_days_ago=90, visits=2)
    await person(db, outlet, 4, visited_days_ago=90, visits=2, erased=True)
    await person(db, outlet, 5)  # never visited
    assert await names(db, outlet) == ["Guest1", "Guest2", "Guest5"]  # opted in, not erased
    assert await names(db, outlet, rule("days_since_last_visit", "gte", 30)) == ["Guest1"]
    assert await names(db, outlet, rule("days_since_last_visit", "lt", 30)) == ["Guest2"]
    assert await names(db, outlet, rule("visits", "gte", 2), rule("tag", "has", "vip")) == [
        "Guest1"
    ]
    assert await names(db, outlet, rule("tag", "not_has", "vip")) == ["Guest2", "Guest5"]
    assert await names(db, outlet, rule("birthday_in_days", "lte", 7)) == ["Guest1"]
    assert await names(db, outlet, rule("birthday_in_days", "lte", 2)) == []
    assert await names(db, outlet, rule("days_since_first_visit", "gte", 100)) == [
        "Guest1",
        "Guest2",
    ]
    assert await segments.count_audience(db, outlet.id, [rule("visits", "eq", 1)]) == 1


async def test_features_are_built_from_paid_bills(
    client: httpx.AsyncClient, owner: Headers, db: AsyncSession, outlet: Outlet
) -> None:
    _, order = await seated_order(client, owner)
    bill = await open_bill(client, owner, order)
    await attach(client, owner, bill, name="Asha", whatsapp_opt_in=True)
    await settle(client, owner, bill)
    assert await segments.compute_features(db, outlet.id) == 1
    await commit(db)
    row = (await db.scalars(select(CustomerFeatures))).one()
    assert (row.visits_90d, row.spend_90d, row.avg_bill) == (1, NET + TAX, NET + TAX)
    assert await names(db, outlet, rule("spend_90d", "gte", NET)) == ["Asha"]
    assert await names(db, outlet, rule("avg_bill", "gt", NET + TAX)) == []
    # An old bill falls out of the window on the next run.
    await db.execute(update(CustomerFeatures).values(visits_90d=9))
    await db.execute(update(Customer).values(visits=0))
    from app.billing.models import Bill

    await db.execute(update(Bill).values(paid_at=utcnow() - timedelta(days=120)))
    await commit(db)
    await segments.compute_features(db, outlet.id)
    await commit(db)
    assert (await db.scalars(select(CustomerFeatures))).one().visits_90d == 0


async def test_preview_and_saved_segments(
    client: httpx.AsyncClient, owner: Headers, waiter: Headers, db: AsyncSession, outlet: Outlet
) -> None:
    await person(db, outlet, 1, visited_days_ago=40, visits=3)
    body = {"rules": [rule("days_since_last_visit", "gte", 30)]}
    assert (await client.post(f"{API}/segments/preview", json=body, headers=owner)).json() == {
        "size": 1
    }
    bad = await client.post(
        f"{API}/segments/preview", json={"rules": [rule("x", "eq", 1)]}, headers=owner
    )
    assert bad.status_code == 422
    made = await client.post(f"{API}/segments", json={"name": "Lapsed", **body}, headers=owner)
    assert made.status_code == 201 and made.json()["size"] == 1
    assert [x["name"] for x in (await client.get(f"{API}/segments", headers=owner)).json()] == [
        "Lapsed"
    ]
    assert (await client.get(f"{API}/segments", headers=waiter)).status_code == 403
    assert (
        await client.delete(f"{API}/segments/{made.json()['id']}", headers=owner)
    ).status_code == 204


# ---- guardrails --------------------------------------------------------------------------------


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 16, hour, minute, tzinfo=UTC)


def test_quiet_hours_push_sends_to_morning() -> None:
    outlet = Outlet(code="X", name="X", timezone="Asia/Kolkata")
    rails = service.Guardrails(outlet, 2, (21, 9), 1000, 80)
    assert rails.send_time(at(5)) == at(5)  # 10:30 in India
    assert rails.send_time(at(17)) == at(3, 30) + timedelta(days=1)  # 22:30 -> 09:00 next day
    assert rails.send_time(at(2)) == at(3, 30)  # 07:30 -> 09:00 same day
    same_day = service.Guardrails(outlet, 2, (13, 15), 1000, 80)  # 13:00 to 15:00 local
    assert same_day.send_time(at(8)) == at(9, 30)  # 13:30 -> 15:00
    assert same_day.send_time(at(5)) == at(5)


# ---- campaigns ---------------------------------------------------------------------------------

LAPSED = [rule("days_since_last_visit", "gte", 30)]


def campaign_body(**extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "name": "Come back",
        "template": "winback",
        "message": "We saved your favourite table.",
        "rules": LAPSED,
        "offer": {"kind": "percent", "value": 1000, "valid_days": 10},
    }
    return body | extra


async def draft(client: httpx.AsyncClient, h: Headers, **extra: Any) -> dict[str, Any]:
    r = await client.post(f"{API}/campaigns", json=campaign_body(**extra), headers=h)
    assert r.status_code == 201, r.text
    out: dict[str, Any] = r.json()
    return out


async def test_campaign_from_draft_to_delivery(
    client: httpx.AsyncClient,
    owner: Headers,
    waiter: Headers,
    db: AsyncSession,
    outlet: Outlet,
    outbox: ConsoleChannel,
    open_hours: None,
) -> None:
    await person(db, outlet, 1, visited_days_ago=40, visits=2)
    await person(db, outlet, 2, visited_days_ago=50, visits=1)
    await person(db, outlet, 3, opt_in=False, visited_days_ago=60, visits=1)
    await person(db, outlet, 4, visited_days_ago=3, visits=4)
    made = await draft(client, owner)
    assert made["status"] == "draft" and made["audience_size"] == 2 and made["offer_id"] is None
    assert (
        await client.post(f"{API}/campaigns", json=campaign_body(), headers=waiter)
    ).status_code == 403
    assert (
        await client.post(f"{API}/campaigns/{made['id']}/approve", headers=waiter)
    ).status_code == 403

    done = (await client.post(f"{API}/campaigns/{made['id']}/approve", headers=owner)).json()
    assert done["status"] == "sent" and done["queued"] == 2 and done["offer_id"]
    assert (
        await client.post(f"{API}/campaigns/{made['id']}/approve", headers=owner)
    ).status_code == 409
    assert await jobs.send_pending() == 2
    assert {to for to, _, _ in outbox.outbox} == {"+919000000001", "+919000000002"}
    code = (await db.scalars(select(Offer))).one().code
    text = outbox.outbox[0][2]
    assert "Guest" in text and code in text and "We saved your favourite table." in text
    assert "Reply STOP" in text

    detail = (await client.get(f"{API}/campaigns/{made['id']}", headers=owner)).json()
    assert (
        detail["stats"]["sent"] == 2
        and detail["stats"]["cost"] == 160
        and detail["stats"]["redeemed"] == 0
    )


async def test_reject_and_cancel(
    client: httpx.AsyncClient, owner: Headers, db: AsyncSession, outlet: Outlet
) -> None:
    await person(db, outlet, 1, visited_days_ago=40)
    first = await draft(client, owner)
    assert (await client.post(f"{API}/campaigns/{first['id']}/reject", headers=owner)).json()[
        "status"
    ] == "rejected"
    assert (
        await client.post(f"{API}/campaigns/{first['id']}/approve", headers=owner)
    ).status_code == 409
    later = await draft(client, owner, send_at=(utcnow() + timedelta(days=2)).isoformat())
    approved = (await client.post(f"{API}/campaigns/{later['id']}/approve", headers=owner)).json()
    assert approved["status"] == "approved"
    cancelled = await client.post(f"{API}/campaigns/{later['id']}/reject", headers=owner)
    assert cancelled.json()["status"] == "cancelled"
    assert (
        await client.post(f"{API}/campaigns/{later['id']}/reject", headers=owner)
    ).status_code == 409


async def test_scheduled_campaign_waits_until_due(
    client: httpx.AsyncClient, owner: Headers, db: AsyncSession, outlet: Outlet, open_hours: None
) -> None:
    await person(db, outlet, 1, visited_days_ago=40)
    later = await draft(client, owner, send_at=(utcnow() + timedelta(hours=3)).isoformat())
    await client.post(f"{API}/campaigns/{later['id']}/approve", headers=owner)
    assert await jobs.launch_due_campaigns() == 0
    await db.execute(update(Campaign).values(send_at=utcnow() - timedelta(minutes=1)))
    await commit(db)
    assert await jobs.launch_due_campaigns() == 1
    assert await jobs.launch_due_campaigns() == 0
    assert (await client.get(f"{API}/campaigns/{later['id']}", headers=owner)).json()[
        "status"
    ] == "sent"


async def test_weekly_cap_skips_over_messaged_customers(
    client: httpx.AsyncClient, owner: Headers, db: AsyncSession, outlet: Outlet, open_hours: None
) -> None:
    await setting(client, owner, "campaigns.weekly_cap", 1)
    await person(db, outlet, 1, visited_days_ago=40)
    first = await draft(client, owner)
    assert (await client.post(f"{API}/campaigns/{first['id']}/approve", headers=owner)).json()[
        "queued"
    ] == 1
    second = await draft(client, owner, name="Again")
    done = (await client.post(f"{API}/campaigns/{second['id']}/approve", headers=owner)).json()
    assert (done["queued"], done["skipped"]) == (0, 1)
    row = (
        await db.scalars(select(OutboundMessage).where(OutboundMessage.skip_reason == "weekly_cap"))
    ).one()
    assert row.status == "skipped" and row.cost == 0


async def test_budget_blocks_a_campaign(
    client: httpx.AsyncClient, owner: Headers, db: AsyncSession, outlet: Outlet, open_hours: None
) -> None:
    for n in (1, 2, 3):
        await person(db, outlet, n, visited_days_ago=40)
    await setting(client, owner, "campaigns.monthly_budget_paise", 160)  # room for two messages
    made = await draft(client, owner)
    blocked = await client.post(f"{API}/campaigns/{made['id']}/approve", headers=owner)
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "over_budget"
    assert (await client.get(f"{API}/campaigns/{made['id']}", headers=owner)).json()[
        "status"
    ] == "draft"
    await setting(client, owner, "campaigns.monthly_budget_paise", 240)
    ok = await client.post(f"{API}/campaigns/{made['id']}/approve", headers=owner)
    assert ok.json()["queued"] == 3


async def test_paused_outlet_sends_nothing(
    client: httpx.AsyncClient, owner: Headers, db: AsyncSession, outlet: Outlet
) -> None:
    await person(db, outlet, 1, visited_days_ago=40)
    made = await draft(client, owner)
    await setting(client, owner, "campaigns.paused", True)
    blocked = await client.post(f"{API}/campaigns/{made['id']}/approve", headers=owner)
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "campaigns_paused"


async def test_content_is_checked(client: httpx.AsyncClient, owner: Headers) -> None:
    for extra in (
        {"template": "otp_code"},
        {"message": "Hi {{1}}"},
        {"message": "two\nlines"},
        {"rules": [rule("bogus", "eq", 1)]},
        {"offer": {"kind": "bogus", "value": 5}},
        {"offer": {"kind": "percent", "value": 5, "valid_days": 400}},
        {"offer_id": str(uuid.uuid4())},
    ):
        r = await client.post(f"{API}/campaigns", json=campaign_body(**extra), headers=owner)
        assert r.status_code in (404, 422), (extra, r.text)


# ---- offer codes on a bill ---------------------------------------------------------------------


async def make_offer(client: httpx.AsyncClient, h: Headers, **extra: Any) -> dict[str, Any]:
    body = {"code": "welcome10", "kind": "percent", "value": 1000} | extra
    r = await client.post(f"{API}/offers", json=body, headers=h)
    assert r.status_code == 201, r.text
    out: dict[str, Any] = r.json()
    return out


async def settle(client: httpx.AsyncClient, h: Headers, bill: dict[str, Any]) -> dict[str, Any]:
    """Issue and pay in cash whatever the bill now totals."""
    await client.post(f"{API}/bills/{bill['id']}/issue", headers=h)
    total = (await client.get(f"{API}/bills/{bill['id']}", headers=h)).json()["total"]
    r = await client.post(
        f"{API}/bills/{bill['id']}/payments", json={"method": "cash", "amount": total}, headers=h
    )
    assert r.status_code == 201, r.text
    out: dict[str, Any] = r.json()
    return out


async def apply(
    client: httpx.AsyncClient, h: Headers, bill: dict[str, Any], code: str
) -> httpx.Response:
    return await client.post(f"{API}/bills/{bill['id']}/offer", json={"code": code}, headers=h)


async def test_offer_code_takes_money_off(client: httpx.AsyncClient, owner: Headers) -> None:
    offer = await make_offer(client, owner)
    assert offer["code"] == "WELCOME10"
    assert (
        await client.post(
            f"{API}/offers", json={"code": "Welcome10", "kind": "amount", "value": 5}, headers=owner
        )
    ).status_code == 409
    _, order = await seated_order(client, owner)
    bill = await open_bill(client, owner, order)
    assert (await apply(client, owner, bill, "welcome10")).status_code == 409  # no customer yet
    await attach(client, owner, bill, name="Asha", whatsapp_opt_in=True)
    r = await apply(client, owner, bill, " welcome10 ")
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["discount"] == NET // 10
    assert (
        out["discounts"][0]["kind"] == "offer"
        and out["discounts"][0]["reason"] == "Offer WELCOME10"
    )
    again = await apply(client, owner, bill, "WELCOME10")
    assert again.status_code == 422 and again.json()["error"]["code"] == "offer_already_used"
    paid = await settle(client, owner, out)
    assert paid["status"] == "paid"
    listed = (await client.get(f"{API}/offers", headers=owner)).json()
    assert listed[0]["redeemed"] == 1


async def test_offer_rules(client: httpx.AsyncClient, owner: Headers) -> None:
    today = utcnow().date()
    await make_offer(client, owner, code="BIGSPEND", min_bill=NET + 1)
    await make_offer(
        client, owner, code="OLDONE", valid_till=(today - timedelta(days=1)).isoformat()
    )
    await make_offer(
        client, owner, code="LATER", valid_from=(today + timedelta(days=1)).isoformat()
    )
    await make_offer(client, owner, code="FLAT", kind="amount", value=900000)
    capped = await make_offer(client, owner, code="CAPPED", max_discount=1000)
    off = await make_offer(client, owner, code="SWITCHED")
    await client.patch(f"{API}/offers/{off['id']}", json={"active": False}, headers=owner)
    _, order = await seated_order(client, owner)
    bill = await open_bill(client, owner, order)
    await attach(client, owner, bill, name="Asha")
    expected = {
        "BIGSPEND": "offer_min_bill",
        "OLDONE": "offer_expired",
        "LATER": "offer_expired",
        "SWITCHED": "offer_invalid",
        "NOSUCH": "offer_invalid",
    }
    for code, error in expected.items():
        r = await apply(client, owner, bill, code)
        assert r.json()["error"]["code"] == error, code
    flat = await apply(client, owner, bill, "FLAT")
    assert flat.json()["discount"] == NET  # never more than the food
    r = await client.delete(
        f"{API}/bills/{bill['id']}/discounts/{flat.json()['discounts'][0]['id']}", headers=owner
    )
    assert r.status_code == 200
    assert (await apply(client, owner, bill, "CAPPED")).json()["discount"] == 1000
    assert capped["max_discount"] == 1000


async def test_use_limits_and_release(
    client: httpx.AsyncClient, owner: Headers, db: AsyncSession
) -> None:
    await make_offer(client, owner, code="ONLYONE", max_redemptions=1)
    _, order = await seated_order(client, owner)
    bill = await open_bill(client, owner, order)
    await attach(client, owner, bill, name="Asha")
    first = await apply(client, owner, bill, "ONLYONE")
    assert first.status_code == 201
    discount_id = first.json()["discounts"][0]["id"]
    await client.delete(f"{API}/bills/{bill['id']}/discounts/{discount_id}", headers=owner)
    assert (await client.get(f"{API}/offers", headers=owner)).json()[0]["redeemed"] == 0
    assert (await apply(client, owner, bill, "ONLYONE")).status_code == 201
    await client.post(f"{API}/bills/{bill['id']}/issue", headers=owner)
    voided = await client.post(
        f"{API}/bills/{bill['id']}/void", json={"reason": "test void"}, headers=owner
    )
    assert voided.status_code == 200, voided.text
    assert (await client.get(f"{API}/offers", headers=owner)).json()[0]["redeemed"] == 0


async def test_guest_applies_a_code(client: httpx.AsyncClient, owner: Headers) -> None:
    await make_offer(client, owner)
    st, order = await seated_order(client, owner)
    await open_bill(client, owner, order)
    await client.put(f"{API}/guest/bill/customer", json={"phone": "98123 45412"}, headers=st.guest)
    r = await client.post(f"{API}/guest/bill/offer", json={"code": "WELCOME10"}, headers=st.guest)
    assert r.status_code == 201, r.text
    assert r.json()["discount"] == NET // 10
    bad = await client.post(f"{API}/guest/bill/offer", json={"code": "NOPE"}, headers=st.guest)
    assert bad.status_code == 404


async def test_campaign_results_track_redemptions(
    client: httpx.AsyncClient, owner: Headers, db: AsyncSession, outlet: Outlet, open_hours: None
) -> None:
    await person(db, outlet, 1, visited_days_ago=40, visits=1)
    # The customer who will redeem is the one who dines, so give them the matching phone.
    await db.execute(
        update(Customer).values(
            phone_hash=customers_hash("98123 45412"), phone_enc=enc("98123 45412")
        )
    )
    await commit(db)
    made = await draft(client, owner)
    await client.post(f"{API}/campaigns/{made['id']}/approve", headers=owner)
    code = (await db.scalars(select(Offer))).one().code
    _, order = await seated_order(client, owner)
    bill = await open_bill(client, owner, order)
    await attach(client, owner, bill)
    applied = await apply(client, owner, bill, code)
    assert applied.status_code == 201, applied.text
    await settle(client, owner, applied.json())
    stats = (await client.get(f"{API}/campaigns/{made['id']}", headers=owner)).json()["stats"]
    assert stats["redeemed"] == 1 and stats["discount"] == NET // 10
    assert (
        stats["revenue"]
        == (await client.get(f"{API}/bills/{bill['id']}", headers=owner)).json()["total"]
    )
    assert stats["visits_after"] == 1


def customers_hash(phone: str) -> str:
    from app.core.phone import normalize_phone
    from app.core.security import keyed_hash

    return keyed_hash(normalize_phone(phone))


def enc(phone: str) -> str:
    from app.core.phone import normalize_phone
    from app.core.security import encrypt

    return encrypt(normalize_phone(phone))


# ---- journeys ----------------------------------------------------------------------------------


def journey_body(**extra: Any) -> dict[str, Any]:
    return {
        "kind": "birthday",
        "message": "Happy birthday! Dinner is on us.",
        "offer_value": 1500,
    } | extra


async def test_birthday_journey(
    client: httpx.AsyncClient,
    owner: Headers,
    waiter: Headers,
    db: AsyncSession,
    outlet: Outlet,
    outbox: ConsoleChannel,
    open_hours: None,
) -> None:
    today = utcnow().date()
    await person(
        db,
        outlet,
        1,
        birthday=date(1990, today.month, min(today.day, 28)) if today.day <= 28 else None,
    )
    if today.day > 28:
        pytest.skip("birthday test needs a day that exists every year")
    await person(db, outlet, 2, birthday=today.replace(year=1990) + timedelta(days=1))
    made = await client.post(f"{API}/journeys", json=journey_body(), headers=owner)
    assert made.status_code == 201 and made.json()["active"] is False
    jid = made.json()["id"]
    assert (
        await client.post(f"{API}/journeys", json=journey_body(), headers=owner)
    ).status_code == 409
    assert (await jobs.run_journeys()) == 0  # not approved yet
    assert (
        await client.patch(f"{API}/journeys/{jid}", json={"active": True}, headers=owner)
    ).status_code == 409
    assert (await client.post(f"{API}/journeys/{jid}/approve", headers=waiter)).status_code == 403
    assert (await client.post(f"{API}/journeys/{jid}/approve", headers=owner)).json()[
        "active"
    ] is True
    assert await jobs.run_journeys() == 1
    assert await jobs.run_journeys() == 0  # once per person per year
    await jobs.send_pending()
    assert [(to, name) for to, name, _ in outbox.outbox] == [("+919000000001", "birthday_offer")]
    assert "Happy birthday" in outbox.outbox[0][2] and "BDAY" in outbox.outbox[0][2]
    # editing the text takes it offline until it is approved again
    edited = await client.patch(
        f"{API}/journeys/{jid}", json={"message": "Many happy returns!"}, headers=owner
    )
    assert edited.json()["active"] is False and edited.json()["approved"] is False


async def test_winback_journey_runs_once_per_visit(
    client: httpx.AsyncClient,
    owner: Headers,
    db: AsyncSession,
    outlet: Outlet,
    outbox: ConsoleChannel,
    open_hours: None,
) -> None:
    await person(db, outlet, 1, visited_days_ago=50, visits=2)
    await person(db, outlet, 2, visited_days_ago=10, visits=2)
    body = journey_body(kind="winback", message="We miss you.", inactive_days=45)
    jid = (await client.post(f"{API}/journeys", json=body, headers=owner)).json()["id"]
    await client.post(f"{API}/journeys/{jid}/approve", headers=owner)
    assert await jobs.run_journeys() == 1
    assert await jobs.run_journeys() == 0
    await jobs.send_pending()
    assert [n for _, n, _ in outbox.outbox] == ["winback"]
    # a pause stops journeys too
    await db.execute(
        update(Customer)
        .where(Customer.name == "Guest2")
        .values(last_visit_at=utcnow() - timedelta(days=60))
    )
    await commit(db)
    await setting(client, owner, "campaigns.paused", True)
    assert await jobs.run_journeys() == 0


async def test_journey_validation(client: httpx.AsyncClient, owner: Headers) -> None:
    assert (
        await client.post(f"{API}/journeys", json=journey_body(kind="holiday"), headers=owner)
    ).status_code == 422
    over = journey_body(offer_kind="percent", offer_value=20000)
    assert (await client.post(f"{API}/journeys", json=over, headers=owner)).status_code == 422


# ---- AI planner --------------------------------------------------------------------------------

GOOD = {
    "name": "Win back lapsed guests",
    "goal": "Bring back guests gone a month",
    "rationale": "12 guests have not visited for a month.",
    "template": "winback",
    "message": "It has been a while. Come and enjoy your favourites.",
    "segment": LAPSED,
    "offer": {"kind": "percent", "value": 15, "min_bill_rupees": 500, "valid_days": 14},
}


def proposal(**extra: Any) -> dict[str, Any]:
    return GOOD | extra


async def test_planner_saves_only_valid_proposals(
    client: httpx.AsyncClient, owner: Headers, waiter: Headers, db: AsyncSession, outlet: Outlet
) -> None:
    await person(db, outlet, 1, visited_days_ago=40, visits=2)
    fake = FakeLLM(
        {
            "campaigns": [
                proposal(),
                proposal(name="Too generous", offer={"kind": "percent", "value": 60}),
                proposal(name="Big flat", offer={"kind": "amount", "value": 5000}),
                proposal(name="Link", message="Visit https://example.com now"),
                proposal(name="Phone", message="Call 98123 45412 today"),
                proposal(name="Bad field", segment=[rule("shoe_size", "eq", 9)]),
                proposal(name="Nobody", segment=[rule("visits", "gte", 99)]),
                proposal(name="Bad template", template="otp_code"),
                {"name": "Junk"},
            ]
        }
    )
    set_llm(fake)
    assert (await client.post(f"{API}/campaigns/plan", headers=waiter)).status_code == 403
    r = await client.post(f"{API}/campaigns/plan", headers=owner)
    assert r.status_code == 201, r.text
    out = r.json()
    assert [d["name"] for d in out["drafts"]] == ["Win back lapsed guests"]
    draft_ = out["drafts"][0]
    assert draft_["source"] == "ai" and draft_["status"] == "draft" and draft_["audience_size"] == 1
    assert draft_["offer_spec"] == {
        "kind": "percent",
        "value": 1500,
        "min_bill": 50000,
        "valid_days": 14,
    }
    assert draft_["rationale"].startswith("12 guests")
    assert len(out["rejected"]) == 2  # only the first three of nine are considered
    # nothing is sent until a person approves it
    assert (await db.scalars(select(OutboundMessage))).all() == []


async def test_planner_only_sees_totals(db: AsyncSession, outlet: Outlet) -> None:
    await person(db, outlet, 1, visited_days_ago=40, visits=2)
    fake = FakeLLM()
    set_llm(fake)
    drafts, rejected = await planner.plan(db, outlet, created_by=None)
    assert drafts == [] and rejected == []
    system, user = fake.calls[0]
    assert "no personal data" in system
    context = json.loads(user)
    assert context["opted_in_customers"] == 1 and context["lapsed_30_to_60_days"] == 1
    assert "Guest1" not in user and "90000" not in user


async def test_planner_without_llm_configured(
    client: httpx.AsyncClient, owner: Headers, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "llm_base_url", None)
    r = await client.post(f"{API}/campaigns/plan", headers=owner)
    assert r.status_code == 422 and r.json()["error"]["code"] == "llm_not_configured"


async def test_openai_compatible_client(monkeypatch: pytest.MonkeyPatch) -> None:
    from pydantic import SecretStr

    settings = get_settings()
    monkeypatch.setattr(settings, "llm_base_url", "https://llm.example/v1/")
    monkeypatch.setattr(settings, "llm_api_key", SecretStr("k"))
    seen: list[httpx.Request] = []

    def good(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": '{"campaigns": []}'}}]}
        )

    llm = OpenAICompatible(httpx.AsyncClient(transport=httpx.MockTransport(good)))
    assert await llm.complete_json("sys", "user") == {"campaigns": []}
    request = seen[0]
    assert str(request.url) == "https://llm.example/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer k"
    body = json.loads(request.content)
    assert (
        body["response_format"] == {"type": "json_object"}
        and body["messages"][0]["content"] == "sys"
    )

    from app.campaigns.llm import LLMError

    for response in (
        httpx.Response(500, text="boom"),
        httpx.Response(200, json={"choices": [{"message": {"content": "not json"}}]}),
        httpx.Response(200, json={"choices": [{"message": {"content": "[1]"}}]}),
        httpx.Response(200, json={"nope": 1}),
    ):
        bad = OpenAICompatible(
            httpx.AsyncClient(transport=httpx.MockTransport(lambda r, x=response: x))
        )
        with pytest.raises(LLMError):
            await bad.complete_json("s", "u")


async def test_vet_converts_units() -> None:
    spec = planner.vet(planner.Proposal.model_validate(GOOD))
    assert spec == {"kind": "percent", "value": 1500, "min_bill": 50000, "valid_days": 14}
    none = planner.vet(planner.Proposal.model_validate(proposal(offer=None)))
    assert none is None


async def test_offer_helpers(db: AsyncSession, outlet: Outlet) -> None:
    assert offers.normalize_code(" ab 12 ") == "AB12"
    one = await offers.get_or_create_daily(
        db, outlet.id, prefix="BDAY", kind="percent", value=500, valid_days=7, description="x"
    )
    two = await offers.get_or_create_daily(
        db, outlet.id, prefix="BDAY", kind="percent", value=500, valid_days=7, description="x"
    )
    assert one.id == two.id and one.code.startswith("BDAY")
