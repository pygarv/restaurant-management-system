import json
from typing import Any

import httpx
import pytest

from app.billing import calc
from app.billing.providers import SandboxProvider
from tests.test_orders import API, Headers, Setup, setup_floor

# Dal Makhani Half 190.00 x2 and Butter Naan 60.00 x3, both 5% GST: net 560.00, tax 28.00.
NET, TAX = 56000, 2800


async def seated_order(
    client: httpx.AsyncClient, owner: Headers, table_index: int = 0
) -> tuple[Setup, dict[str, Any]]:
    st = await setup_floor(client, owner)
    half = next(v for v in st.dal["variants"] if v["name"] == "Half")
    r = await client.post(
        f"{API}/orders",
        json={
            "table_id": st.table["id"],
            "items": [
                {"item_id": st.dal["id"], "variant_id": half["id"], "quantity": 2},
                {"item_id": st.naan["id"], "quantity": 3},
            ],
        },
        headers=owner,
    )
    assert r.status_code == 201, r.text
    return st, r.json()


async def open_bill(
    client: httpx.AsyncClient, owner: Headers, order: dict[str, Any]
) -> dict[str, Any]:
    r = await client.post(f"{API}/sessions/{order['session_id']}/bill", headers=owner)
    assert r.status_code == 200, r.text
    bill: dict[str, Any] = r.json()
    return bill


# ---- arithmetic --------------------------------------------------------------------------------


def test_allocate_always_adds_up() -> None:
    for total in (0, 1, 7, 100, 9999):
        for weights in ([1, 1, 1], [5, 3], [1000, 1, 1], [0, 4], []):
            shares = calc.allocate(total, weights)
            assert sum(shares) == (total if sum(weights) else 0)
            assert all(x >= 0 for x in shares)


def test_compute_exclusive_with_discount_and_service_charge() -> None:
    lines = [calc.LineIn(38000, 500), calc.LineIn(18000, 500), calc.LineIn(10000, 1800)]
    t = calc.compute(lines, discount=6600, service_charge_bp=1000)
    assert t.net == 66000 and t.discount == 6600
    assert t.service_charge == 5940  # 10% of 59400
    assert t.taxable == 59400 + 5940
    assert t.total % 100 == 0
    assert t.taxable + t.cgst + t.sgst + t.round_off == t.total
    assert t.cgst == t.sgst
    assert sum(x.taxable for x in t.lines) == t.taxable


def test_compute_inclusive_prices() -> None:
    t = calc.compute([calc.LineIn(10500, 500)], inclusive=True)
    assert t.net == 10000 and t.cgst == 250 and t.sgst == 250 and t.total == 10500


def test_discount_cannot_exceed_bill() -> None:
    t = calc.compute([calc.LineIn(10000, 500)], discount=99999)
    assert t.discount == 10000 and t.total == 0


def test_equal_parts() -> None:
    assert calc.equal_parts(10000, 3) == [3334, 3333, 3333]
    assert sum(calc.equal_parts(12345, 7)) == 12345


# ---- the visit from order to payment -----------------------------------------------------------


async def test_full_visit_with_discount_split_payment_and_tip(
    client: httpx.AsyncClient, owner: Headers
) -> None:
    st, order = await seated_order(client, owner)
    bill = await open_bill(client, owner, order)
    assert bill["status"] == "open" and bill["net"] == NET
    assert bill["total"] == NET + TAX and bill["cgst"] == bill["sgst"] == 1400

    with_discount = await client.post(
        f"{API}/bills/{bill['id']}/discounts",
        json={"mode": "percent", "value": 1000, "reason": "Regular guest"},
        headers=owner,
    )
    d = with_discount.json()
    assert d["discount"] == 5600 and d["taxable"] == 50400
    assert d["total"] == 52900 and d["round_off"] == -20

    issued = (await client.post(f"{API}/bills/{bill['id']}/issue", headers=owner)).json()
    assert issued["status"] == "issued"
    assert issued["invoice_number"].startswith("INV/") and issued["invoice_number"].endswith(
        "/00001"
    )
    # an issued bill is frozen
    assert (
        await client.post(
            f"{API}/bills/{bill['id']}/discounts",
            json={"mode": "amount", "value": 100, "reason": "x"},
            headers=owner,
        )
    ).status_code == 409

    first = await client.post(
        f"{API}/bills/{bill['id']}/payments",
        json={"method": "cash", "amount": 20000},
        headers=owner,
    )
    assert first.json()["status"] == "issued" and first.json()["balance"] == 32900
    too_much = await client.post(
        f"{API}/bills/{bill['id']}/payments", json={"method": "upi", "amount": 99999}, headers=owner
    )
    assert too_much.status_code == 422
    done = (
        await client.post(
            f"{API}/bills/{bill['id']}/payments",
            json={"method": "upi", "amount": 32900, "tip": 3000, "reference": "UPI123"},
            headers=owner,
        )
    ).json()
    assert done["status"] == "paid" and done["balance"] == 0 and done["tips"] == 3000

    orders = (
        await client.get(f"{API}/orders", params={"session_id": order["session_id"]}, headers=owner)
    ).json()
    assert {o["status"] for o in orders} == {"paid"}
    view = (await client.get(f"{API}/floor", headers=owner)).json()
    assert view["tables"][0]["state"] == "cleaning"


async def test_issue_waits_for_acceptance_and_blocks_new_orders(
    client: httpx.AsyncClient, owner: Headers
) -> None:
    st = await setup_floor(client, owner)
    placed = (
        await client.post(
            f"{API}/guest/orders", json={"items": [{"item_id": st.naan["id"]}]}, headers=st.guest
        )
    ).json()
    bill = await open_bill(client, owner, placed)
    assert (await client.post(f"{API}/bills/{bill['id']}/issue", headers=owner)).status_code == 409
    await client.post(f"{API}/orders/{placed['id']}/accept", headers=owner)
    assert (await client.post(f"{API}/bills/{bill['id']}/issue", headers=owner)).status_code == 200
    again = await client.post(
        f"{API}/guest/orders", json={"items": [{"item_id": st.naan["id"]}]}, headers=st.guest
    )
    assert again.status_code == 409


async def test_cannot_close_table_with_unbilled_or_unpaid_bill(
    client: httpx.AsyncClient, owner: Headers
) -> None:
    _, order = await seated_order(client, owner)
    sid = order["session_id"]
    assert (await client.post(f"{API}/sessions/{sid}/close", headers=owner)).status_code == 409
    bill = await open_bill(client, owner, order)
    await client.post(f"{API}/bills/{bill['id']}/issue", headers=owner)
    unpaid = await client.post(f"{API}/sessions/{sid}/close", headers=owner)
    assert unpaid.status_code == 409 and "unpaid" in unpaid.json()["error"]["message"]


async def test_removing_a_dish_from_an_open_bill(client: httpx.AsyncClient, owner: Headers) -> None:
    _, order = await seated_order(client, owner)
    bill = await open_bill(client, owner, order)
    naan = next(i for i in bill["items"] if i["name"].startswith("Butter"))
    r = await client.post(
        f"{API}/bills/{bill['id']}/items/{naan['id']}/void",
        json={"reason": "Wrong dish"},
        headers=owner,
    )
    assert r.json()["net"] == 38000
    # a cancelled order item disappears from the bill on refresh
    dal = next(i for i in order["items"] if i["name"].startswith("Dal"))
    await client.post(f"{API}/order-items/{dal['id']}/cancel", json={"reason": "x"}, headers=owner)
    after = (await client.post(f"{API}/sessions/{order['session_id']}/bill", headers=owner)).json()
    assert {i["name"] for i in after["items"]} == {"Butter Naan"}


async def test_permissions(client: httpx.AsyncClient, owner: Headers, waiter: Headers) -> None:
    _, order = await seated_order(client, owner)
    bill = await open_bill(client, owner, order)
    deny = await client.post(
        f"{API}/bills/{bill['id']}/discounts",
        json={"mode": "percent", "value": 500, "reason": "x"},
        headers=waiter,
    )
    assert deny.status_code == 403
    assert (await client.get(f"{API}/bills/{bill['id']}", headers=waiter)).status_code == 200
    assert (await client.post(f"{API}/bills/{bill['id']}/issue", headers=waiter)).status_code == 403


# ---- online payment ----------------------------------------------------------------------------


async def test_guest_pays_online_in_sandbox(client: httpx.AsyncClient, owner: Headers) -> None:
    st, order = await seated_order(client, owner)
    bill = await open_bill(client, owner, order)
    early = await client.post(f"{API}/guest/bill/pay", json={}, headers=st.guest)
    assert early.status_code == 409  # not issued yet
    await client.post(f"{API}/bills/{bill['id']}/issue", headers=owner)
    mine = (await client.get(f"{API}/guest/bill", headers=st.guest)).json()
    assert mine["status"] == "issued" and mine["balance"] == NET + TAX

    pay = (await client.post(f"{API}/guest/bill/pay", json={"tip": 2000}, headers=st.guest)).json()
    assert pay["provider"] == "sandbox" and pay["checkout_url"].startswith("/pay/sandbox/")
    pending = (
        await client.get(f"{API}/guest/payments/{pay['payment_id']}", headers=st.guest)
    ).json()
    assert pending["status"] == "pending"

    done = await client.post(
        f"{API}/guest/payments/{pay['payment_id']}/sandbox-pay", headers=st.guest
    )
    assert done.json()["status"] == "success"
    final = (await client.get(f"{API}/bills/{bill['id']}", headers=owner)).json()
    assert final["status"] == "paid" and final["tips"] == 2000


async def test_webhook_signature_and_idempotence(client: httpx.AsyncClient, owner: Headers) -> None:
    st, order = await seated_order(client, owner)
    bill = await open_bill(client, owner, order)
    await client.post(f"{API}/bills/{bill['id']}/issue", headers=owner)
    pay = (
        await client.post(f"{API}/guest/bill/pay", json={"amount": 10000}, headers=st.guest)
    ).json()
    ref = pay["checkout_url"].rsplit("/", 1)[1]
    body = json.dumps({"provider_ref": ref, "ok": True}).encode()
    bad = await client.post(
        f"{API}/payments/webhook/sandbox", content=body, headers={"x-sandbox-signature": "nope"}
    )
    assert bad.status_code == 401
    sig = SandboxProvider().sign(body)
    for _ in range(2):  # a repeated delivery must not pay twice
        ok = await client.post(
            f"{API}/payments/webhook/sandbox", content=body, headers={"x-sandbox-signature": sig}
        )
        assert ok.status_code == 200
    now = (await client.get(f"{API}/bills/{bill['id']}", headers=owner)).json()
    assert now["paid"] == 10000 and now["status"] == "issued"
    # a newer attempt supersedes the pending one
    again = (await client.post(f"{API}/guest/bill/pay", json={}, headers=st.guest)).json()
    assert again["amount"] == NET + TAX - 10000


async def test_failed_online_payment_leaves_bill_unpaid(
    client: httpx.AsyncClient, owner: Headers
) -> None:
    st, order = await seated_order(client, owner)
    bill = await open_bill(client, owner, order)
    await client.post(f"{API}/bills/{bill['id']}/issue", headers=owner)
    pay = (await client.post(f"{API}/guest/bill/pay", json={}, headers=st.guest)).json()
    ref = pay["checkout_url"].rsplit("/", 1)[1]
    body = json.dumps({"provider_ref": ref, "ok": False, "error": "declined"}).encode()
    await client.post(
        f"{API}/payments/webhook/sandbox",
        content=body,
        headers={"x-sandbox-signature": SandboxProvider().sign(body)},
    )
    got = (await client.get(f"{API}/bills/{bill['id']}", headers=owner)).json()
    assert got["paid"] == 0 and got["status"] == "issued"


# ---- refunds and voids -------------------------------------------------------------------------


async def test_refund_then_void_issues_credit_note_and_reopens_visit(
    client: httpx.AsyncClient, owner: Headers
) -> None:
    _, order = await seated_order(client, owner)
    bill = await open_bill(client, owner, order)
    await client.post(f"{API}/bills/{bill['id']}/issue", headers=owner)
    paid = (
        await client.post(
            f"{API}/bills/{bill['id']}/payments",
            json={"method": "cash", "amount": NET + TAX},
            headers=owner,
        )
    ).json()
    assert paid["status"] == "paid"
    blocked = await client.post(
        f"{API}/bills/{bill['id']}/void", json={"reason": "Wrong"}, headers=owner
    )
    assert blocked.status_code == 409
    pid = paid["payments"][0]["id"]
    over = await client.post(
        f"{API}/bills/{bill['id']}/payments/{pid}/refund",
        json={"amount": NET + TAX + 1, "reason": "x"},
        headers=owner,
    )
    assert over.status_code == 422
    refunded = (
        await client.post(
            f"{API}/bills/{bill['id']}/payments/{pid}/refund",
            json={"amount": NET + TAX, "reason": "Billing error"},
            headers=owner,
        )
    ).json()
    assert refunded["paid"] == 0 and refunded["status"] == "issued"
    voided = await client.post(
        f"{API}/bills/{bill['id']}/void", json={"reason": "Billing error"}, headers=owner
    )
    assert voided.json()["status"] == "void"
    floor = (await client.get(f"{API}/floor", headers=owner)).json()
    assert floor["tables"][0]["state"] == "occupied"  # the visit is open again for a new bill
    fresh = await open_bill(client, owner, order)
    assert fresh["id"] != bill["id"] and fresh["status"] == "open"
    assert (
        (await client.post(f"{API}/bills/{fresh['id']}/issue", headers=owner))
        .json()["invoice_number"]
        .endswith("/00002")
    )


async def test_void_unpaid_issued_bill(client: httpx.AsyncClient, owner: Headers) -> None:
    _, order = await seated_order(client, owner)
    bill = await open_bill(client, owner, order)
    await client.post(f"{API}/bills/{bill['id']}/issue", headers=owner)
    r = await client.post(
        f"{API}/bills/{bill['id']}/void", json={"reason": "Guest left"}, headers=owner
    )
    assert r.json()["status"] == "void"
    orders = (
        await client.get(f"{API}/orders", params={"session_id": order["session_id"]}, headers=owner)
    ).json()
    assert orders[0]["status"] == "accepted"


# ---- splitting, documents, day close -----------------------------------------------------------


async def test_equal_and_item_split(client: httpx.AsyncClient, owner: Headers) -> None:
    _, order = await seated_order(client, owner)
    bill = await open_bill(client, owner, order)
    await client.post(f"{API}/bills/{bill['id']}/issue", headers=owner)
    eq = (
        await client.get(
            f"{API}/bills/{bill['id']}/equal-split", params={"parts": 3}, headers=owner
        )
    ).json()
    assert sum(eq["amounts"]) == NET + TAX
    dal = [i["id"] for i in bill["items"] if i["name"].startswith("Dal")]
    naan = [i["id"] for i in bill["items"] if i["name"].startswith("Butter")]
    r = (
        await client.post(
            f"{API}/bills/{bill['id']}/split", json={"groups": [dal, naan]}, headers=owner
        )
    ).json()
    assert sum(r["amounts"]) == NET + TAX and r["shared"] == 0
    assert r["amounts"][0] > r["amounts"][1]
    dup = await client.post(
        f"{API}/bills/{bill['id']}/split", json={"groups": [dal, dal]}, headers=owner
    )
    assert dup.status_code == 422


async def test_invoice_pdf_and_bill_print(client: httpx.AsyncClient, owner: Headers) -> None:
    _, order = await seated_order(client, owner)
    bill = await open_bill(client, owner, order)
    assert (
        await client.get(f"{API}/bills/{bill['id']}/invoice.pdf", headers=owner)
    ).status_code == 409
    await client.post(f"{API}/bills/{bill['id']}/issue", headers=owner)
    pdf = await client.get(f"{API}/bills/{bill['id']}/invoice.pdf", headers=owner)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    jobs = (
        await client.get(f"{API}/print/jobs", params={"status": "queued"}, headers=owner)
    ).json()
    assert any(j["kind"] == "bill" for j in jobs)


async def test_service_charge_and_inclusive_pricing_settings(
    client: httpx.AsyncClient, owner: Headers
) -> None:
    await setup_floor(client, owner)
    await client.put(f"{API}/settings/service_charge_percent", json={"value": 10}, headers=owner)
    _, order = await seated_order(client, owner)
    bill = await open_bill(client, owner, order)
    assert bill["service_charge"] == 5600
    assert bill["taxable"] == 61600 and bill["total"] == 64700
    await client.put(f"{API}/settings/service_charge_percent", json={"value": 0}, headers=owner)
    await client.put(f"{API}/settings/prices_include_tax", json={"value": True}, headers=owner)
    again = (await client.post(f"{API}/sessions/{order['session_id']}/bill", headers=owner)).json()
    assert again["net"] == 53333 and again["total"] == NET  # gross 56000 stays the total


async def test_day_close(client: httpx.AsyncClient, owner: Headers) -> None:
    _, order = await seated_order(client, owner)
    bill = await open_bill(client, owner, order)
    summary = (await client.get(f"{API}/billing/day-summary", headers=owner)).json()
    assert summary["open_sessions"] == 1 and summary["unsettled_bills"] == 1
    blocked = await client.post(f"{API}/billing/day-close", json={"counted_cash": 0}, headers=owner)
    assert blocked.status_code == 409
    await client.post(f"{API}/bills/{bill['id']}/issue", headers=owner)
    await client.post(
        f"{API}/bills/{bill['id']}/payments",
        json={"method": "cash", "amount": 30000, "tip": 500},
        headers=owner,
    )
    await client.post(
        f"{API}/bills/{bill['id']}/payments",
        json={"method": "upi", "amount": NET + TAX - 30000},
        headers=owner,
    )
    s = (await client.get(f"{API}/billing/day-summary", headers=owner)).json()
    assert s["bills_paid"] == 1 and s["gross"] == NET + TAX
    assert s["by_method"] == {"cash": 30500, "upi": NET + TAX - 30000}
    assert s["expected_cash"] == 30500 and s["tips"] == 500
    closed = (
        await client.post(
            f"{API}/billing/day-close", json={"counted_cash": 30000, "note": "short"}, headers=owner
        )
    ).json()
    assert closed["closed"] is True and closed["variance"] == -500
    again = await client.post(f"{API}/billing/day-close", json={"counted_cash": 0}, headers=owner)
    assert again.status_code == 409
    history = (await client.get(f"{API}/billing/day-closes", headers=owner)).json()
    assert history[0]["variance"] == -500


async def test_unknown_provider_webhook(client: httpx.AsyncClient) -> None:
    r = await client.post(f"{API}/payments/webhook/nope", content=b"{}")
    assert r.status_code == 404


@pytest.mark.parametrize("path", ["/bills", "/billing/day-summary"])
async def test_billing_requires_sign_in(client: httpx.AsyncClient, path: str) -> None:
    assert (await client.get(f"{API}{path}")).status_code == 401
