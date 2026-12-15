import csv
import io
import re
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app import jobs
from app.core.models import Outlet
from app.core.timeutil import business_date
from app.db import utcnow
from app.messaging import channels
from app.messaging.channels import ConsoleChannel
from app.reports import alerts
from app.reports.router import _cell
from tests.test_billing import NET, TAX, open_bill, seated_order
from tests.test_campaigns import person, setting
from tests.test_customers import attach, pay_in_full
from tests.test_inventory import ingredient, put_recipe, stock
from tests.test_orders import API, Headers, setup_floor

TOTAL = NET + TAX
OWNER_PHONE = "98765 43210"


@pytest.fixture(autouse=True)
def outbox() -> Iterator[ConsoleChannel]:
    channel = ConsoleChannel()
    channels.set_channel(channel)
    yield channel
    channels.set_channel(None)


async def sold_one(client: httpx.AsyncClient, owner: Headers, **customer: Any) -> dict[str, Any]:
    _, order = await seated_order(client, owner)
    bill = await open_bill(client, owner, order)
    await attach(client, owner, bill, **customer)
    return await pay_in_full(client, owner, bill)


async def get(client: httpx.AsyncClient, h: Headers, path: str, **params: Any) -> Any:
    r = await client.get(f"{API}/reports/{path}", params=params, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


# ---- reports -----------------------------------------------------------------------------------


async def test_sales_by_day_hour_and_weekday(
    client: httpx.AsyncClient, owner: Headers, outlet: Outlet
) -> None:
    await sold_one(client, owner, name="Asha", whatsapp_opt_in=True)
    today = business_date(outlet.timezone)
    (day,) = await get(client, owner, "sales", group="day")
    assert day["key"] == today.isoformat() and day["bills"] == 1
    assert (
        day["sales"] == TOTAL
        and day["food"] == NET
        and day["tax"] == TAX
        and day["avg_bill"] == TOTAL
    )
    (hour,) = await get(client, owner, "sales", group="hour")
    assert re.fullmatch(r"\d\d:00", hour["key"])
    (weekday,) = await get(client, owner, "sales", group="weekday")
    assert weekday["key"] == today.strftime("%A")
    old = today - timedelta(days=30)
    assert (
        await get(
            client,
            owner,
            "sales",
            **{"from": old.isoformat(), "to": (old + timedelta(days=3)).isoformat()},
        )
        == []
    )


async def test_item_payment_and_waiter_reports(client: httpx.AsyncClient, owner: Headers) -> None:
    await sold_one(client, owner)
    items = await get(client, owner, "items")
    assert {i["item"]: (i["quantity"], i["cancelled"]) for i in items} == {
        "Dal Makhani (Half)": (2, 0),
        "Butter Naan": (3, 0),
    }
    assert items[0]["revenue"] >= items[1]["revenue"]
    (cash,) = await get(client, owner, "payments")
    assert cash == {
        "method": "cash",
        "payments": 1,
        "amount": TOTAL,
        "refunded": 0,
        "net": TOTAL,
        "tips": 0,
    }
    (who,) = await get(client, owner, "waiters")
    assert who["orders"] == 1 and who["sales"] == NET and who["waiter"].startswith("owner")


async def test_refunds_show_in_payments(client: httpx.AsyncClient, owner: Headers) -> None:
    paid = await sold_one(client, owner)
    payment = (await client.get(f"{API}/bills/{paid['id']}", headers=owner)).json()["payments"][0]
    r = await client.post(
        f"{API}/bills/{paid['id']}/payments/{payment['id']}/refund",
        json={"amount": 10000, "reason": "cold food"},
        headers=owner,
    )
    assert r.status_code == 200, r.text
    (cash,) = await get(client, owner, "payments")
    assert cash["refunded"] == 10000 and cash["net"] == TOTAL - 10000


async def test_customer_report(client: httpx.AsyncClient, owner: Headers) -> None:
    await sold_one(client, owner, name="Asha", whatsapp_opt_in=True)
    report = await get(client, owner, "customers")
    assert (
        report["total"],
        report["opted_in"],
        report["new"],
        report["active"],
        report["returning"],
    ) == (1, 1, 1, 1, 0)
    assert report["top"] == [
        {"name": "Asha", "phone": "+91 98••• ••412", "visits": 1, "spend": TOTAL}
    ]


async def test_campaign_report(
    client: httpx.AsyncClient, owner: Headers, db: AsyncSession, outlet: Outlet
) -> None:
    await setting(client, owner, "campaigns.quiet_start_hour", 0)
    await setting(client, owner, "campaigns.quiet_end_hour", 0)
    await person(db, outlet, 1, visited_days_ago=40, visits=2)
    body = {
        "name": "Come back",
        "template": "winback",
        "message": "We miss you.",
        "rules": [{"field": "days_since_last_visit", "op": "gte", "value": 30}],
    }
    made = (await client.post(f"{API}/campaigns", json=body, headers=owner)).json()
    assert (await get(client, owner, "dashboard"))["campaigns_to_approve"] == 1
    await client.post(f"{API}/campaigns/{made['id']}/approve", headers=owner)
    await jobs.send_pending()
    (row,) = await get(client, owner, "campaigns")
    assert (
        row["campaign"] == "Come back"
        and row["sent"] == 1
        and row["cost"] == 80
        and row["net_gain"] == -80
    )


async def test_dashboard(client: httpx.AsyncClient, owner: Headers, waiter: Headers) -> None:
    await sold_one(client, owner)
    d = await get(client, owner, "dashboard")
    assert (d["bills"], d["sales"], d["avg_bill"], d["open_bills"], d["low_stock"]) == (
        1,
        TOTAL,
        TOTAL,
        0,
        0,
    )
    assert d["last_week"] == {"bills": 0, "sales": 0}
    assert d["top_items"][0]["item"] and len(d["by_hour"]) == 1
    assert (await client.get(f"{API}/reports/dashboard", headers=waiter)).status_code == 403


async def test_dashboard_counts_live_work(client: httpx.AsyncClient, owner: Headers) -> None:
    await seated_order(client, owner)
    d = await get(client, owner, "dashboard")
    assert d["live_orders"] == 1 and d["bills"] == 0


async def test_range_limits(client: httpx.AsyncClient, owner: Headers) -> None:
    bad = {"from": "2026-12-10", "to": "2026-12-01"}
    assert (await client.get(f"{API}/reports/sales", params=bad, headers=owner)).status_code == 422
    wide = {"from": "2024-01-01", "to": "2026-12-01"}
    assert (await client.get(f"{API}/reports/items", params=wide, headers=owner)).status_code == 422
    r = await client.get(f"{API}/reports/sales", params={"group": "year"}, headers=owner)
    assert r.status_code == 422


async def test_csv_download(client: httpx.AsyncClient, owner: Headers) -> None:
    await sold_one(client, owner)
    r = await client.get(f"{API}/reports/sales", params={"format": "csv"}, headers=owner)
    assert r.headers["content-type"].startswith("text/csv")
    assert "sales-by-day.csv" in r.headers["content-disposition"]
    (row,) = list(csv.DictReader(io.StringIO(r.text)))
    assert row["sales"] == f"{TOTAL / 100:.2f}" and row["bills"] == "1"
    empty = await client.get(
        f"{API}/reports/sales",
        params={"format": "csv", "from": "2020-01-01", "to": "2020-01-02"},
        headers=owner,
    )
    assert empty.text == ""


def test_csv_cells_cannot_run_as_formulas() -> None:
    assert _cell("item", "=HYPERLINK(1)") == "'=HYPERLINK(1)"
    assert _cell("item", "Dal") == "Dal"
    assert _cell("sales", 12345) == "123.45"
    assert _cell("bills", 3) == 3


# ---- owner alerts ------------------------------------------------------------------------------


async def texts(outbox: ConsoleChannel) -> list[str]:
    await jobs.send_pending()
    return [text for _, name, text in outbox.outbox if name == "owner_alert"]


async def test_no_alerts_without_an_owner_phone(
    client: httpx.AsyncClient, owner: Headers, outbox: ConsoleChannel
) -> None:
    st = await setup_floor(client, owner)
    await client.post(f"{API}/guest/feedback", json={"rating": 1}, headers=st.guest)
    assert await texts(outbox) == []


async def test_alerts_reach_the_owner(
    client: httpx.AsyncClient, owner: Headers, outbox: ConsoleChannel
) -> None:
    await setting(client, owner, "owner_phone", OWNER_PHONE)
    await setting(client, owner, "large_order_alert_paise", 50000)
    st = await setup_floor(client, owner)
    flour = await ingredient(client, owner, "Flour", low_threshold=250)
    await stock(client, owner, flour, 300, 1200)
    await put_recipe(
        client, owner, st.naan["id"], [{"ingredient_id": flour["id"], "quantity": 100}]
    )
    r = await client.post(
        f"{API}/orders",
        json={"table_id": st.table["id"], "items": [{"item_id": st.naan["id"], "quantity": 1}]},
        headers=owner,
    )
    assert r.status_code == 201, r.text  # uses 100 g: 200 left, below 250
    await client.post(
        f"{API}/guest/feedback", json={"rating": 1, "comment": "Cold food"}, headers=st.guest
    )
    big = await client.post(
        f"{API}/orders",
        json={"table_id": st.table["id"], "items": [{"item_id": st.naan["id"], "quantity": 40}]},
        headers=owner,
    )
    assert big.status_code == 201, big.text
    sent = await texts(outbox)
    assert any("Low stock: Flour, 200 g left." in t for t in sent)
    assert any('1 out of 5. They wrote: "Cold food"' in t for t in sent)
    assert any(re.search(r"Large order #\d+: ₹[\d,]+\.", t) for t in sent)
    assert {to for to, name, _ in outbox.outbox if name == "owner_alert"} == {"+919876543210"}


async def test_an_alert_is_not_repeated_within_hours(
    db: AsyncSession,
    outlet: Outlet,
    client: httpx.AsyncClient,
    owner: Headers,
    outbox: ConsoleChannel,
) -> None:
    await setting(client, owner, "owner_phone", OWNER_PHONE)
    for _ in range(3):
        await alerts.notify_owner(db, outlet.id, "Low stock: Rice, 5 kg left.")
    await db.commit()
    assert len(await texts(outbox)) == 1
    from sqlalchemy import update

    from app.messaging.models import OutboundMessage

    await db.execute(update(OutboundMessage).values(created_at=utcnow() - timedelta(hours=13)))
    await db.commit()
    await alerts.notify_owner(db, outlet.id, "Low stock: Rice, 5 kg left.")
    await db.commit()
    assert len(await texts(outbox)) == 2


async def test_day_close_and_failed_print_alerts(
    client: httpx.AsyncClient,
    owner: Headers,
    outbox: ConsoleChannel,
    db: AsyncSession,
    outlet: Outlet,
) -> None:
    await setting(client, owner, "owner_phone", OWNER_PHONE)
    await sold_one(client, owner)
    r = await client.post(f"{API}/billing/day-close", json={"counted_cash": TOTAL}, headers=owner)
    assert r.status_code in (200, 201), r.text
    sent = await texts(outbox)
    assert any("is closed: 1 bills, ₹588 in sales." in t for t in sent)
    from app.core import hooks

    await hooks.fire("print.failed", db, outlet_id=outlet.id, title="KOT 12")
    await db.commit()
    assert any("A print job failed: KOT 12" in t for t in await texts(outbox))
