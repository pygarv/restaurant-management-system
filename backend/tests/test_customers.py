import uuid
from datetime import timedelta
from typing import Any

import httpx
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.customers import service
from app.customers.models import PointsLedger
from app.db import commit, utcnow
from tests.test_billing import NET, TAX, open_bill, seated_order
from tests.test_orders import API, Headers

PHONE = "98123 45412"
E164 = "+919812345412"


async def attach(
    client: httpx.AsyncClient, h: Headers, bill: dict[str, Any], **extra: Any
) -> dict[str, Any]:
    r = await client.put(
        f"{API}/bills/{bill['id']}/customer", json={"phone": PHONE, **extra}, headers=h
    )
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


async def customer_by_phone(client: httpx.AsyncClient, h: Headers) -> dict[str, Any]:
    r = await client.get(f"{API}/customers/lookup", params={"phone": PHONE}, headers=h)
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


async def pay_in_full(
    client: httpx.AsyncClient, h: Headers, bill: dict[str, Any]
) -> dict[str, Any]:
    await client.post(f"{API}/bills/{bill['id']}/issue", headers=h)
    r = await client.post(
        f"{API}/bills/{bill['id']}/payments",
        json={"method": "cash", "amount": NET + TAX},
        headers=h,
    )
    out: dict[str, Any] = r.json()
    return out


def test_tiers() -> None:
    tiers = [{"name": "Silver", "min_spend": 0}, {"name": "Gold", "min_spend": 1000}]
    assert service.tier_for(0, tiers) == "Silver"
    assert service.tier_for(1000, tiers) == "Gold"
    assert service.tier_for(5, []) is None


async def test_phone_at_billing_earns_points_and_stats(
    client: httpx.AsyncClient, owner: Headers
) -> None:
    _, order = await seated_order(client, owner)
    bill = await open_bill(client, owner, order)
    await attach(client, owner, bill, name="Asha", whatsapp_opt_in=True)
    paid = await pay_in_full(client, owner, bill)
    assert paid["status"] == "paid"
    c = await customer_by_phone(client, owner)
    assert c["phone"] == E164 and c["name"] == "Asha"
    assert c["points"] == 560  # one point per rupee of the pre-tax amount
    assert c["visits"] == 1 and c["lifetime_spend"] == NET + TAX
    assert c["tier"] == "Silver" and c["whatsapp_opt_in"] is True
    detail = (await client.get(f"{API}/customers/{c['id']}", headers=owner)).json()
    assert detail["points_ledger"][0]["reason"] == "earn"
    assert detail["consent"][0] == {
        "granted": True,
        "source": "staff",
        "created_at": detail["consent"][0]["created_at"],
    }


async def test_consent_only_on_explicit_yes(client: httpx.AsyncClient, owner: Headers) -> None:
    _, order = await seated_order(client, owner)
    bill = await open_bill(client, owner, order)
    await attach(client, owner, bill, whatsapp_opt_in=False)
    c = await customer_by_phone(client, owner)
    assert c["whatsapp_opt_in"] is False
    r = await client.post(
        f"{API}/customers/{c['id']}/consent", json={"granted": True}, headers=owner
    )
    assert r.json()["whatsapp_opt_in"] is True
    r = await client.post(
        f"{API}/customers/{c['id']}/consent",
        json={"granted": False, "source": "stop_reply"},
        headers=owner,
    )
    assert r.json()["whatsapp_opt_in"] is False
    detail = (await client.get(f"{API}/customers/{c['id']}", headers=owner)).json()
    assert [(x["granted"], x["source"]) for x in detail["consent"]] == [
        (False, "stop_reply"),
        (True, "staff"),
    ]


async def test_phone_masking_and_permissions(
    client: httpx.AsyncClient, owner: Headers, waiter: Headers, make_user: Any, login: Any
) -> None:
    _, order = await seated_order(client, owner)
    bill = await open_bill(client, owner, order)
    await attach(client, owner, bill)
    cashier = await login(await make_user("cashier"))
    listed = (await client.get(f"{API}/customers", headers=cashier)).json()
    assert listed["total"] == 1 and listed["items"][0]["phone"] == "+91 98••• ••412"
    assert (await client.get(f"{API}/customers", headers=waiter)).status_code == 403
    full = (await client.get(f"{API}/customers", headers=owner)).json()
    assert full["items"][0]["phone"] == E164
    by_phone = (await client.get(f"{API}/customers", params={"q": PHONE}, headers=cashier)).json()
    assert by_phone["total"] == 1
    assert (await client.get(f"{API}/customers", params={"q": "zzz"}, headers=cashier)).json()[
        "total"
    ] == 0
    bad = await client.put(
        f"{API}/bills/{bill['id']}/customer", json={"phone": "123"}, headers=cashier
    )
    assert bad.status_code == 422


async def test_redeem_points_restore_and_void(client: httpx.AsyncClient, owner: Headers) -> None:
    _, order = await seated_order(client, owner)
    bill = await open_bill(client, owner, order)
    await attach(client, owner, bill)
    c = await customer_by_phone(client, owner)
    url = f"{API}/bills/{bill['id']}/redeem-points"
    assert (
        await client.post(url, json={"points": 100}, headers=owner)
    ).status_code == 422  # none yet
    await client.post(
        f"{API}/customers/{c['id']}/points", json={"delta": 500, "reason": "Welcome"}, headers=owner
    )
    assert (
        await client.post(url, json={"points": 50}, headers=owner)
    ).status_code == 422  # below minimum
    r = await client.post(url, json={"points": 200}, headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["discount"] == 2000
    assert (await customer_by_phone(client, owner))["points"] == 300
    # removing the discount gives the points back
    discount_id = r.json()["discounts"][0]["id"]
    await client.delete(f"{API}/bills/{bill['id']}/discounts/{discount_id}", headers=owner)
    assert (await customer_by_phone(client, owner))["points"] == 500
    # redeem again, pay, then void: points come back and the earned points are reversed
    await client.post(url, json={"points": 200}, headers=owner)
    current = (await client.get(f"{API}/bills/{bill['id']}", headers=owner)).json()
    await client.post(f"{API}/bills/{bill['id']}/issue", headers=owner)
    await client.post(
        f"{API}/bills/{bill['id']}/payments",
        json={"method": "cash", "amount": current["total"]},
        headers=owner,
    )
    after_pay = await customer_by_phone(client, owner)
    assert after_pay["points"] == 300 + 540 and after_pay["visits"] == 1
    pid = (await client.get(f"{API}/bills/{bill['id']}", headers=owner)).json()["payments"][0]["id"]
    await client.post(
        f"{API}/bills/{bill['id']}/payments/{pid}/refund",
        json={"amount": current["total"], "reason": "x"},
        headers=owner,
    )
    await client.post(f"{API}/bills/{bill['id']}/void", json={"reason": "x"}, headers=owner)
    back = await customer_by_phone(client, owner)
    assert back["points"] == 500 and back["visits"] == 0 and back["lifetime_spend"] == 0


async def test_cannot_redeem_more_than_bill(client: httpx.AsyncClient, owner: Headers) -> None:
    _, order = await seated_order(client, owner)
    bill = await open_bill(client, owner, order)
    await attach(client, owner, bill)
    c = await customer_by_phone(client, owner)
    await client.post(
        f"{API}/customers/{c['id']}/points", json={"delta": 9000, "reason": "x"}, headers=owner
    )
    r = await client.post(
        f"{API}/bills/{bill['id']}/redeem-points", json={"points": 6000}, headers=owner
    )
    assert r.status_code == 422
    no_customer = await open_bill(client, owner, order)
    assert no_customer["id"] == bill["id"]


async def test_wallet_topup_bonus_spend_and_refund(
    client: httpx.AsyncClient, owner: Headers
) -> None:
    _, order = await seated_order(client, owner)
    bill = await open_bill(client, owner, order)
    await attach(client, owner, bill)
    c = await customer_by_phone(client, owner)
    pay = f"{API}/bills/{bill['id']}/pay-wallet"
    await client.post(f"{API}/bills/{bill['id']}/issue", headers=owner)
    assert (await client.post(pay, json={}, headers=owner)).status_code == 422  # empty wallet
    t = await client.post(
        f"{API}/customers/{c['id']}/wallet/topup",
        json={"amount": 100000, "method": "upi"},
        headers=owner,
    )
    assert t.json()["wallet"] == 110000  # 10% bonus
    part = await client.post(pay, json={"amount": 20000}, headers=owner)
    assert part.json()["paid"] == 20000
    assert (await customer_by_phone(client, owner))["wallet"] == 90000
    rest = await client.post(pay, json={}, headers=owner)
    assert rest.json()["status"] == "paid"
    assert (await customer_by_phone(client, owner))["wallet"] == 110000 - (NET + TAX)
    # refunding a wallet payment puts the money back in the wallet
    payments = rest.json()["payments"]
    first = payments[0]
    await client.post(
        f"{API}/bills/{bill['id']}/payments/{first['id']}/refund",
        json={"amount": 20000, "reason": "x"},
        headers=owner,
    )
    assert (await customer_by_phone(client, owner))["wallet"] == 110000 - (NET + TAX) + 20000


async def test_guest_flow(client: httpx.AsyncClient, owner: Headers) -> None:
    from tests.test_orders import setup_floor

    st = await setup_floor(client, owner)
    placed = (
        await client.post(
            f"{API}/guest/orders",
            json={"items": [{"item_id": st.dal["id"], "quantity": 3}]},
            headers=st.guest,
        )
    ).json()
    await client.post(f"{API}/orders/{placed['id']}/accept", headers=owner)
    # someone else's number shows nothing until it is verified
    r = await client.put(
        f"{API}/guest/bill/customer",
        json={"phone": PHONE, "name": "Asha", "whatsapp_opt_in": True},
        headers=st.guest,
    )
    assert r.status_code == 200, r.text
    assert r.json() == {
        "phone": "+91 98••• ••412",
        "verified": False,
        "name": None,
        "points": None,
        "wallet": None,
        "tier": None,
        "points_value": None,
    }
    c = await customer_by_phone(client, owner)
    await client.post(
        f"{API}/customers/{c['id']}/points", json={"delta": 400, "reason": "x"}, headers=owner
    )
    await client.post(
        f"{API}/customers/{c['id']}/wallet/topup",
        json={"amount": 10000, "method": "cash"},
        headers=owner,
    )
    blocked = await client.post(
        f"{API}/guest/bill/redeem-points", json={"points": 100}, headers=st.guest
    )
    assert blocked.status_code == 403 and blocked.json()["error"]["code"] == "phone_not_verified"

    otp = (await client.post(f"{API}/guest/customer/otp", headers=st.guest)).json()
    assert otp["sent"] and len(otp["dev_code"]) == 6
    again = await client.post(f"{API}/guest/customer/otp", headers=st.guest)
    assert again.status_code == 429
    wrong = await client.post(
        f"{API}/guest/customer/verify", json={"code": "000000"}, headers=st.guest
    )
    assert wrong.status_code == 422
    ok = await client.post(
        f"{API}/guest/customer/verify", json={"code": otp["dev_code"]}, headers=st.guest
    )
    assert (
        ok.json()["verified"] is True
        and ok.json()["points"] == 400
        and ok.json()["wallet"] == 11000
    )
    assert ok.json()["points_value"] == 4000

    redeemed = await client.post(
        f"{API}/guest/bill/redeem-points", json={"points": 300}, headers=st.guest
    )
    assert redeemed.status_code == 200, redeemed.text
    assert redeemed.json()["discount"] == 3000
    bill = (await client.post(f"{API}/sessions/{placed['session_id']}/bill", headers=owner)).json()
    await client.post(f"{API}/bills/{bill['id']}/issue", headers=owner)
    late = await client.post(
        f"{API}/guest/bill/redeem-points", json={"points": 100}, headers=st.guest
    )
    assert late.status_code == 409
    paid = await client.post(f"{API}/guest/bill/pay-wallet", json={}, headers=st.guest)
    assert paid.status_code == 201
    assert paid.json()["payments"][0]["method"] == "wallet"
    assert paid.json()["payments"][0]["amount"] == 11000  # all the wallet holds


async def test_wrong_otp_attempts_are_limited(client: httpx.AsyncClient, owner: Headers) -> None:
    from tests.test_orders import setup_floor

    st = await setup_floor(client, owner)
    await client.put(f"{API}/guest/bill/customer", json={"phone": PHONE}, headers=st.guest)
    otp = (await client.post(f"{API}/guest/customer/otp", headers=st.guest)).json()
    for _ in range(5):
        await client.post(f"{API}/guest/customer/verify", json={"code": "111111"}, headers=st.guest)
    late = await client.post(
        f"{API}/guest/customer/verify", json={"code": otp["dev_code"]}, headers=st.guest
    )
    assert late.status_code == 422


async def test_points_expire_oldest_first(
    client: httpx.AsyncClient, owner: Headers, db: AsyncSession, outlet: Any
) -> None:
    c = (await client.post(f"{API}/customers", json={"phone": PHONE}, headers=owner)).json()
    await client.post(
        f"{API}/customers/{c['id']}/points", json={"delta": 300, "reason": "old"}, headers=owner
    )
    await client.post(
        f"{API}/customers/{c['id']}/points", json={"delta": 200, "reason": "new"}, headers=owner
    )
    await db.execute(
        update(PointsLedger)
        .where(PointsLedger.delta == 300)
        .values(expires_at=utcnow() - timedelta(days=1))
    )
    await commit(db)
    # spending 100 uses the old (expired-soonest) points first, so only 200 expire
    from app.customers.models import Customer

    row = await db.get(Customer, uuid.UUID(c["id"]))
    assert row is not None
    await service.add_points(db, row, -100, "redeem")
    assert await service.expire_points(db, outlet.id) == 1
    await commit(db)
    assert (await customer_by_phone(client, owner))["points"] == 200


async def test_merge_moves_balances(client: httpx.AsyncClient, owner: Headers) -> None:
    a = (
        await client.post(
            f"{API}/customers", json={"phone": "9812345412", "name": "A"}, headers=owner
        )
    ).json()
    b = (await client.post(f"{API}/customers", json={"phone": "9876543210"}, headers=owner)).json()
    await client.post(
        f"{API}/customers/{a['id']}/points", json={"delta": 100, "reason": "x"}, headers=owner
    )
    await client.post(
        f"{API}/customers/{b['id']}/points", json={"delta": 50, "reason": "x"}, headers=owner
    )
    same = await client.post(
        f"{API}/customers/merge", json={"source_id": a["id"], "target_id": a["id"]}, headers=owner
    )
    assert same.status_code == 422
    r = await client.post(
        f"{API}/customers/merge", json={"source_id": b["id"], "target_id": a["id"]}, headers=owner
    )
    assert r.json()["points"] == 150
    assert (await client.get(f"{API}/customers/{b['id']}", headers=owner)).status_code == 404
    assert (await client.get(f"{API}/customers", headers=owner)).json()["total"] == 1


async def test_erasure_removes_identity(client: httpx.AsyncClient, owner: Headers) -> None:
    c = (
        await client.post(
            f"{API}/customers",
            json={"phone": PHONE, "name": "Asha", "whatsapp_opt_in": True},
            headers=owner,
        )
    ).json()
    assert (await client.delete(f"{API}/customers/{c['id']}", headers=owner)).status_code == 204
    assert (await client.get(f"{API}/customers/{c['id']}", headers=owner)).status_code == 404
    assert (
        await client.get(f"{API}/customers/lookup", params={"phone": PHONE}, headers=owner)
    ).status_code == 404
    again = (await client.post(f"{API}/customers", json={"phone": PHONE}, headers=owner)).json()
    assert again["id"] != c["id"] and again["name"] is None and again["whatsapp_opt_in"] is False


async def test_reservation_creates_customer_and_seating_links_it(
    client: httpx.AsyncClient, owner: Headers
) -> None:
    table = (await client.post(f"{API}/tables/bulk", json={"count": 1}, headers=owner)).json()[0]
    when = (utcnow() + timedelta(hours=2)).isoformat()
    res = (
        await client.post(
            f"{API}/reservations",
            json={
                "name": "Meera",
                "phone": PHONE,
                "guests": 2,
                "starts_at": when,
                "table_id": table["id"],
            },
            headers=owner,
        )
    ).json()
    c = await customer_by_phone(client, owner)
    assert c["name"] == "Meera" and c["whatsapp_opt_in"] is False
    sitting = (
        await client.post(f"{API}/reservations/{res['id']}/seat", json={}, headers=owner)
    ).json()
    assert sitting["customer_id"] == c["id"]


async def test_cash_topup_counts_in_the_drawer(client: httpx.AsyncClient, owner: Headers) -> None:
    c = (await client.post(f"{API}/customers", json={"phone": PHONE}, headers=owner)).json()
    await client.post(
        f"{API}/customers/{c['id']}/wallet/topup",
        json={"amount": 20000, "method": "cash"},
        headers=owner,
    )
    await client.post(
        f"{API}/customers/{c['id']}/wallet/topup",
        json={"amount": 5000, "method": "upi"},
        headers=owner,
    )
    s = (await client.get(f"{API}/billing/day-summary", headers=owner)).json()
    assert s["expected_cash"] == 20000
