from datetime import timedelta
from typing import Any

import httpx

from app.core import ratelimit
from app.core.models import Outlet
from app.db import utcnow

API = "/api/v1"
Headers = dict[str, str]


async def make_tables(client: httpx.AsyncClient, h: Headers, count: int = 3, seats: int = 4) -> Any:
    r = await client.post(f"{API}/tables/bulk", json={"count": count, "seats": seats}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


async def test_bulk_tables_numbering_and_unique_tokens(
    client: httpx.AsyncClient, owner: Headers
) -> None:
    first = await make_tables(client, owner, 3)
    assert [t["number"] for t in first] == [1, 2, 3]
    second = await make_tables(client, owner, 2)
    assert [t["number"] for t in second] == [4, 5]
    tokens = {t["qr_token"] for t in first + second}
    assert len(tokens) == 5
    dup = await client.post(f"{API}/tables", json={"number": 2}, headers=owner)
    assert dup.status_code == 409


async def test_waiter_cannot_edit_floor_plan(
    client: httpx.AsyncClient, owner: Headers, waiter: Headers
) -> None:
    r = await client.post(f"{API}/tables/bulk", json={"count": 1}, headers=waiter)
    assert r.status_code == 403
    assert (await client.get(f"{API}/floor", headers=waiter)).status_code == 200


async def test_rotate_qr_invalidates_old_code(client: httpx.AsyncClient, owner: Headers) -> None:
    table = (await make_tables(client, owner, 1))[0]
    old = table["qr_token"]
    r = await client.post(f"{API}/tables/{table['id']}/rotate-qr", headers=owner)
    assert r.json()["qr_token"] != old
    assert (await client.post(f"{API}/guest/session", json={"qr_token": old})).status_code == 404


async def test_seat_move_merge_close_cycle(client: httpx.AsyncClient, owner: Headers) -> None:
    t1, t2, t3 = await make_tables(client, owner, 3)
    r = await client.post(f"{API}/tables/{t1['id']}/seat", json={"guests": 3}, headers=owner)
    assert r.status_code == 201
    sid = r.json()["id"]
    again = await client.post(f"{API}/tables/{t1['id']}/seat", json={}, headers=owner)
    assert again.status_code == 409

    moved = await client.post(
        f"{API}/sessions/{sid}/move", json={"table_id": t2["id"]}, headers=owner
    )
    assert moved.json()["table_id"] == t2["id"]

    merged = await client.post(
        f"{API}/sessions/{sid}/merge", json={"table_ids": [t3["id"]]}, headers=owner
    )
    assert set(merged.json()["table_ids"]) == {t2["id"], t3["id"]}
    busy = await client.post(f"{API}/tables/{t3['id']}/seat", json={}, headers=owner)
    assert busy.status_code == 409

    view = (await client.get(f"{API}/floor", headers=owner)).json()
    states = {t["table"]["number"]: t["state"] for t in view["tables"]}
    assert states == {1: "free", 2: "occupied", 3: "occupied"}

    closed = await client.post(f"{API}/sessions/{sid}/close", headers=owner)
    assert closed.json()["status"] == "closed"
    view = (await client.get(f"{API}/floor", headers=owner)).json()
    states = {t["table"]["number"]: t["state"] for t in view["tables"]}
    assert states == {1: "free", 2: "cleaning", 3: "cleaning"}
    await client.post(f"{API}/tables/{t2['id']}/clean", headers=owner)
    assert (await client.post(f"{API}/sessions/{sid}/close", headers=owner)).status_code == 409


async def test_guest_scan_joins_shared_session(client: httpx.AsyncClient, owner: Headers) -> None:
    ratelimit.reset()
    table = (await make_tables(client, owner, 1))[0]
    a = (await client.post(f"{API}/guest/session", json={"qr_token": table["qr_token"]})).json()
    b = (await client.post(f"{API}/guest/session", json={"qr_token": table["qr_token"]})).json()
    assert a["session_id"] == b["session_id"]
    assert a["table"]["number"] == 1
    assert a["outlet"]["code"] == "TADKA"
    guest = {"Authorization": f"Bearer {a['token']}"}
    menu = await client.get(f"{API}/guest/menu", headers=guest)
    assert menu.status_code == 200
    # a staff token is not a guest token
    assert (await client.get(f"{API}/guest/menu", headers=owner)).status_code == 401
    view = (await client.get(f"{API}/floor", headers=owner)).json()
    assert view["tables"][0]["state"] == "occupied"
    assert view["tables"][0]["session"]["source"] == "qr"


async def test_guest_scan_rate_limited(client: httpx.AsyncClient) -> None:
    ratelimit.reset()
    codes = [
        (await client.post(f"{API}/guest/session", json={"qr_token": "x" * 12})).status_code
        for _ in range(31)
    ]
    assert codes[:30] == [404] * 30
    assert codes[30] == 429
    ratelimit.reset()


async def test_reservation_lifecycle_and_masking(
    client: httpx.AsyncClient, owner: Headers, waiter: Headers
) -> None:
    table = (await make_tables(client, owner, 1, seats=4))[0]
    when = (utcnow() + timedelta(hours=3)).isoformat()
    body = {
        "name": "Asha",
        "phone": "98123 45412",
        "guests": 3,
        "starts_at": when,
        "table_id": table["id"],
    }
    r = await client.post(f"{API}/reservations", json=body, headers=owner)
    assert r.status_code == 201, r.text
    res = r.json()
    assert res["status"] == "confirmed"
    assert res["phone"] == "+919812345412"
    seen = (await client.get(f"{API}/reservations", headers=waiter)).json()
    assert seen[0]["phone"] == "+91 98••• ••412"

    clash = await client.post(f"{API}/reservations", json={**body, "name": "Ravi"}, headers=owner)
    assert clash.status_code == 409

    avail = await client.get(
        f"{API}/reservations/availability",
        params={"starts_at": when, "guests": 2},
        headers=owner,
    )
    assert avail.json() == []

    seated = await client.post(f"{API}/reservations/{res['id']}/seat", json={}, headers=owner)
    assert seated.status_code == 200
    assert seated.json()["guests"] == 3
    again = await client.post(f"{API}/reservations/{res['id']}/cancel", headers=owner)
    assert again.status_code == 409


async def test_guest_booking_request_needs_confirmation(
    client: httpx.AsyncClient, owner: Headers
) -> None:
    ratelimit.reset()
    table = (await make_tables(client, owner, 1))[0]
    when = (utcnow() + timedelta(days=1)).isoformat()
    body = {
        "outlet_code": "tadka",
        "name": "Meera",
        "phone": "9876543210",
        "guests": 2,
        "starts_at": when,
    }
    r = await client.post(f"{API}/guest/reservations", json=body)
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "requested"
    rid = r.json()["id"]
    no_table = await client.post(f"{API}/reservations/{rid}/confirm", json={}, headers=owner)
    assert no_table.status_code == 422
    ok = await client.post(
        f"{API}/reservations/{rid}/confirm", json={"table_id": table["id"]}, headers=owner
    )
    assert ok.json()["status"] == "confirmed"
    past = await client.post(
        f"{API}/guest/reservations",
        json={**body, "starts_at": (utcnow() - timedelta(days=1)).isoformat()},
    )
    assert past.status_code == 422
    bad = await client.post(f"{API}/guest/reservations", json={**body, "phone": "12345"})
    assert bad.status_code == 422
    ratelimit.reset()


async def test_no_show_sweep(
    client: httpx.AsyncClient, owner: Headers, db: Any, outlet: Outlet
) -> None:
    from app.db import commit
    from app.floor import service

    table = (await make_tables(client, owner, 1))[0]
    when = (utcnow() + timedelta(minutes=20)).isoformat()
    body = {
        "name": "Late",
        "phone": "9812345412",
        "guests": 2,
        "starts_at": when,
        "table_id": table["id"],
    }
    rid = (await client.post(f"{API}/reservations", json=body, headers=owner)).json()["id"]
    assert await service.mark_no_shows(db, outlet.id) == 0
    await client.patch(
        f"{API}/reservations/{rid}",
        json={"starts_at": (utcnow() + timedelta(minutes=1)).isoformat()},
        headers=owner,
    )
    from sqlalchemy import update

    from app.floor.models import Reservation

    await db.execute(update(Reservation).values(starts_at=utcnow() - timedelta(minutes=30)))
    assert await service.mark_no_shows(db, outlet.id) == 1
    await commit(db)
    rows = (await client.get(f"{API}/reservations", headers=owner)).json()
    assert rows[0]["status"] == "no_show"


async def test_other_outlet_table_looks_missing(
    client: httpx.AsyncClient, owner: Headers, db: Any, outlet: Outlet
) -> None:
    from app.core import identity

    other = await identity.create_outlet(db, code="OTHER", name="Other")
    await db.commit()
    from app.floor.models import Table

    t = Table(outlet_id=other.id, number=1, qr_token="o" * 20)
    db.add(t)
    await db.commit()
    r = await client.post(f"{API}/tables/{t.id}/seat", json={}, headers=owner)
    assert r.status_code == 404


async def test_phone_helpers() -> None:
    from app.core.errors import Unprocessable
    from app.core.phone import mask_phone, normalize_phone

    assert normalize_phone("098123 45412") == "+919812345412"
    assert normalize_phone("+44 20 7946 0958") == "+442079460958"
    for bad in ("12345", "5812345412", "abc"):
        try:
            normalize_phone(bad)
        except Unprocessable:
            continue
        raise AssertionError(bad)
    assert mask_phone("+919812345412") == "+91 98••• ••412"
