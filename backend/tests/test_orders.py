import uuid
from datetime import timedelta
from typing import Any

import httpx
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import ratelimit
from app.db import utcnow
from app.orders.models import GuestRequest

API = "/api/v1"
Headers = dict[str, str]


class Setup:
    def __init__(
        self, table: dict[str, Any], guest: Headers, dal: dict[str, Any], naan: dict[str, Any]
    ):
        self.table, self.guest, self.dal, self.naan = table, guest, dal, naan


async def setup_floor(client: httpx.AsyncClient, owner: Headers) -> Setup:
    ratelimit.reset()
    await client.put(f"{API}/settings/auto_accept_orders", json={"value": False}, headers=owner)
    cat = (await client.post(f"{API}/categories", json={"name": "Mains"}, headers=owner)).json()
    dal = (
        await client.post(
            f"{API}/menu/items",
            json={
                "category_id": cat["id"],
                "name": "Dal Makhani",
                "price": 29000,
                "variants": [
                    {"name": "Half", "price": 19000},
                    {"name": "Full", "price": 29000, "is_default": True},
                ],
            },
            headers=owner,
        )
    ).json()
    naan = (
        await client.post(
            f"{API}/menu/items",
            json={
                "category_id": cat["id"],
                "name": "Butter Naan",
                "price": 6000,
                "tax_rate_bp": 500,
            },
            headers=owner,
        )
    ).json()
    tables = (await client.post(f"{API}/tables/bulk", json={"count": 2}, headers=owner)).json()
    joined = (
        await client.post(f"{API}/guest/session", json={"qr_token": tables[0]["qr_token"]})
    ).json()
    return Setup(tables[0], {"Authorization": f"Bearer {joined['token']}"}, dal, naan)


async def test_guest_order_flow(client: httpx.AsyncClient, owner: Headers) -> None:
    st = await setup_floor(client, owner)
    half = next(v for v in st.dal["variants"] if v["name"] == "Half")
    r = await client.post(
        f"{API}/guest/orders",
        json={
            "items": [
                {"item_id": st.dal["id"], "variant_id": half["id"], "quantity": 2},
                {"item_id": st.naan["id"], "quantity": 3, "note": "crisp"},
            ]
        },
        headers=st.guest,
    )
    assert r.status_code == 201, r.text
    order = r.json()
    assert order["status"] == "placed"
    assert order["subtotal"] == 2 * 19000 + 3 * 6000
    assert order["table_number"] == 1
    assert {i["name"] for i in order["items"]} == {"Dal Makhani", "Butter Naan"}

    # staff accepts, then moves items through the kitchen
    ok = await client.post(f"{API}/orders/{order['id']}/accept", headers=owner)
    assert ok.json()["status"] == "accepted"
    ids = [i["id"] for i in order["items"]]
    for status in ("preparing", "ready"):
        for iid in ids:
            r = await client.post(
                f"{API}/order-items/{iid}/status", json={"status": status}, headers=owner
            )
            assert r.status_code == 200, r.text
        assert r.json()["status"] == status
    skip = await client.post(
        f"{API}/order-items/{ids[0]}/status", json={"status": "preparing"}, headers=owner
    )
    assert skip.status_code == 409
    for iid in ids:
        r = await client.post(
            f"{API}/order-items/{iid}/status", json={"status": "served"}, headers=owner
        )
    assert r.json()["status"] == "served"
    mine = (await client.get(f"{API}/guest/orders", headers=st.guest)).json()
    assert mine[0]["status"] == "served"


async def test_default_variant_and_required_choice(
    client: httpx.AsyncClient, owner: Headers
) -> None:
    st = await setup_floor(client, owner)
    r = await client.post(
        f"{API}/guest/orders", json={"items": [{"item_id": st.dal["id"]}]}, headers=st.guest
    )
    assert r.json()["items"][0]["variant_name"] == "Full"
    assert r.json()["items"][0]["unit_price"] == 29000


async def test_modifier_rules(client: httpx.AsyncClient, owner: Headers) -> None:
    st = await setup_floor(client, owner)
    group = (
        await client.post(
            f"{API}/modifier-groups",
            json={
                "name": "Spice",
                "min_select": 1,
                "max_select": 1,
                "options": [
                    {"name": "Mild", "price_delta": 0},
                    {"name": "Extra cheese", "price_delta": 2000},
                ],
            },
            headers=owner,
        )
    ).json()
    await client.patch(
        f"{API}/menu/items/{st.naan['id']}",
        json={"modifier_group_ids": [group["id"]]},
        headers=owner,
    )
    line: dict[str, Any] = {"item_id": st.naan["id"]}
    missing = await client.post(f"{API}/guest/orders", json={"items": [line]}, headers=st.guest)
    assert missing.status_code == 422
    stranger = await client.post(
        f"{API}/guest/orders",
        json={"items": [{**line, "modifier_option_ids": [str(uuid.uuid4())]}]},
        headers=st.guest,
    )
    assert stranger.status_code == 422
    option = group["options"][1]["id"]
    ok = await client.post(
        f"{API}/guest/orders",
        json={"items": [{**line, "modifier_option_ids": [option], "quantity": 2}]},
        headers=st.guest,
    )
    assert ok.status_code == 201, ok.text
    assert ok.json()["subtotal"] == (6000 + 2000) * 2


async def test_unavailable_item_is_refused(client: httpx.AsyncClient, owner: Headers) -> None:
    st = await setup_floor(client, owner)
    await client.put(
        f"{API}/menu/items/{st.naan['id']}/availability", json={"available": False}, headers=owner
    )
    r = await client.post(
        f"{API}/guest/orders", json={"items": [{"item_id": st.naan["id"]}]}, headers=st.guest
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "sold_out"


async def test_guest_cancel_only_before_acceptance(
    client: httpx.AsyncClient, owner: Headers
) -> None:
    st = await setup_floor(client, owner)
    body = {"items": [{"item_id": st.naan["id"]}]}
    first = (await client.post(f"{API}/guest/orders", json=body, headers=st.guest)).json()
    done = await client.post(
        f"{API}/guest/order-items/{first['items'][0]['id']}/cancel", headers=st.guest
    )
    assert done.json()["status"] == "cancelled"
    second = (await client.post(f"{API}/guest/orders", json=body, headers=st.guest)).json()
    await client.post(f"{API}/orders/{second['id']}/accept", headers=owner)
    late = await client.post(
        f"{API}/guest/order-items/{second['items'][0]['id']}/cancel", headers=st.guest
    )
    assert late.status_code == 409


async def test_staff_cancel_needs_permission_and_reason(
    client: httpx.AsyncClient, owner: Headers, waiter: Headers
) -> None:
    st = await setup_floor(client, owner)
    placed = await client.post(
        f"{API}/orders",
        json={"table_id": st.table["id"], "items": [{"item_id": st.naan["id"], "quantity": 2}]},
        headers=waiter,
    )
    assert placed.status_code == 201
    order = placed.json()
    assert order["status"] == "accepted"  # staff orders skip the waiting step
    item_id = order["items"][0]["id"]
    assert (
        await client.post(
            f"{API}/order-items/{item_id}/cancel", json={"reason": "x"}, headers=waiter
        )
    ).status_code == 403
    assert (
        await client.post(f"{API}/order-items/{item_id}/cancel", json={"reason": ""}, headers=owner)
    ).status_code == 422
    r = await client.post(
        f"{API}/orders/{order['id']}/cancel", json={"reason": "Guest left"}, headers=owner
    )
    assert r.json()["status"] == "cancelled"
    assert r.json()["subtotal"] == 0


async def test_staff_order_seats_empty_table(client: httpx.AsyncClient, owner: Headers) -> None:
    st = await setup_floor(client, owner)
    other = (await client.get(f"{API}/tables", headers=owner)).json()[1]
    r = await client.post(
        f"{API}/orders",
        json={"table_id": other["id"], "items": [{"item_id": st.naan["id"]}]},
        headers=owner,
    )
    assert r.status_code == 201
    view = (await client.get(f"{API}/floor", headers=owner)).json()
    assert {t["table"]["number"]: t["state"] for t in view["tables"]} == {
        1: "occupied",
        2: "occupied",
    }


async def test_table_order_rate_limit(
    client: httpx.AsyncClient, owner: Headers, db: AsyncSession
) -> None:
    st = await setup_floor(client, owner)
    body = {"items": [{"item_id": st.naan["id"]}]}
    for _ in range(10):
        assert (
            await client.post(f"{API}/guest/orders", json=body, headers=st.guest)
        ).status_code == 201
    r = await client.post(f"{API}/guest/orders", json=body, headers=st.guest)
    assert r.status_code == 429


async def test_numbers_are_sequential(client: httpx.AsyncClient, owner: Headers) -> None:
    st = await setup_floor(client, owner)
    body = {"items": [{"item_id": st.naan["id"]}]}
    nums = [
        (await client.post(f"{API}/guest/orders", json=body, headers=st.guest)).json()["number"]
        for _ in range(3)
    ]
    assert nums == [1, 2, 3]


async def test_requests_dedupe_cooldown_and_resolve(
    client: httpx.AsyncClient, owner: Headers, db: AsyncSession
) -> None:
    st = await setup_floor(client, owner)
    a = await client.post(f"{API}/guest/requests", json={"kind": "water"}, headers=st.guest)
    b = await client.post(f"{API}/guest/requests", json={"kind": "water"}, headers=st.guest)
    assert a.json()["id"] == b.json()["id"]
    bill = await client.post(f"{API}/guest/requests", json={"kind": "bill"}, headers=st.guest)
    assert bill.status_code == 200
    open_ = (await client.get(f"{API}/requests", headers=owner)).json()
    assert {r["kind"] for r in open_} == {"water", "bill"}
    assert open_[0]["table_number"] == 1
    res = await client.post(f"{API}/requests/{a.json()['id']}/resolve", headers=owner)
    assert res.json()["status"] == "done"
    again = await client.post(f"{API}/guest/requests", json={"kind": "water"}, headers=st.guest)
    assert again.status_code == 429
    await db.execute(update(GuestRequest).values(created_at=utcnow() - timedelta(minutes=10)))
    await db.commit()
    later = await client.post(f"{API}/guest/requests", json={"kind": "water"}, headers=st.guest)
    assert later.status_code == 200
    assert later.json()["id"] != a.json()["id"]
    floor = (await client.get(f"{API}/floor", headers=owner)).json()
    assert floor["tables"][0]["session"]["bill_requested_at"] is not None


async def test_feedback_once_per_visit(client: httpx.AsyncClient, owner: Headers) -> None:
    st = await setup_floor(client, owner)
    r = await client.post(
        f"{API}/guest/feedback", json={"rating": 5, "comment": "Great"}, headers=st.guest
    )
    assert r.status_code == 201
    assert (
        await client.post(f"{API}/guest/feedback", json={"rating": 1}, headers=st.guest)
    ).status_code == 409
    assert (
        await client.post(f"{API}/guest/feedback", json={"rating": 9}, headers=st.guest)
    ).status_code == 422
    listed = (await client.get(f"{API}/feedback", headers=owner)).json()
    assert [f["rating"] for f in listed] == [5]


async def test_closed_session_blocks_orders(client: httpx.AsyncClient, owner: Headers) -> None:
    st = await setup_floor(client, owner)
    session_id = (await client.get(f"{API}/floor", headers=owner)).json()["tables"][0]["session"][
        "id"
    ]
    await client.post(f"{API}/sessions/{session_id}/close", headers=owner)
    r = await client.post(
        f"{API}/guest/orders", json={"items": [{"item_id": st.naan["id"]}]}, headers=st.guest
    )
    assert r.status_code == 409


async def test_hooks_fire_on_place_and_cancel(client: httpx.AsyncClient, owner: Headers) -> None:
    from app.core import hooks

    seen: list[str] = []

    async def placed(session: AsyncSession, **kw: Any) -> None:
        seen.append("placed")

    async def cancelled(session: AsyncSession, **kw: Any) -> None:
        seen.append(f"cancelled:{kw['was']}")

    hooks._handlers["order.placed"].append(placed)
    hooks._handlers["order_item.cancelled"].append(cancelled)
    try:
        st = await setup_floor(client, owner)
        order = (
            await client.post(
                f"{API}/orders",
                json={"table_id": st.table["id"], "items": [{"item_id": st.naan["id"]}]},
                headers=owner,
            )
        ).json()
        await client.post(
            f"{API}/order-items/{order['items'][0]['id']}/cancel",
            json={"reason": "oops"},
            headers=owner,
        )
    finally:
        hooks._handlers["order.placed"].remove(placed)
        hooks._handlers["order_item.cancelled"].remove(cancelled)
    assert seen == ["placed", "cancelled:accepted"]


def test_derive_status() -> None:
    from app.orders.service import derive_status

    assert derive_status(["served", "cancelled"]) == "served"
    assert derive_status(["ready", "preparing"]) == "preparing"
    assert derive_status(["cancelled"]) == "cancelled"
    assert derive_status(["placed", "ready"]) == "placed"


async def test_guest_auto_accept_setting(client: httpx.AsyncClient, owner: Headers) -> None:
    st = await setup_floor(client, owner)
    await client.put(f"{API}/settings/auto_accept_orders", json={"value": True}, headers=owner)
    r = await client.post(
        f"{API}/guest/orders", json={"items": [{"item_id": st.naan["id"]}]}, headers=st.guest
    )
    assert r.json()["status"] == "accepted"
