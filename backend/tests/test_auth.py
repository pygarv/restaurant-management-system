import uuid

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import identity
from app.core.models import Outlet, RefreshToken
from tests.conftest import Login, MakeUser

API = "/api/v1"


async def test_login_returns_session(client: httpx.AsyncClient, make_user: MakeUser) -> None:
    user = await make_user("manager")
    r = await client.post(
        f"{API}/auth/login", json={"identifier": user.email, "password": "Passw0rd!"}
    )
    assert r.status_code == 200
    body = r.json()
    assert body["role"] == "manager"
    assert body["user"]["email"] == user.email
    assert body["outlets"][0]["code"] == "TADKA"
    assert "orders.read" in body["permissions"]
    assert "rms_refresh" in r.cookies


async def test_wrong_password_is_rejected(client: httpx.AsyncClient, make_user: MakeUser) -> None:
    user = await make_user()
    r = await client.post(f"{API}/auth/login", json={"identifier": user.email, "password": "nope"})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthorized"


async def test_lockout_after_repeated_failures(
    client: httpx.AsyncClient, make_user: MakeUser
) -> None:
    user = await make_user()
    for _ in range(5):
        await client.post(f"{API}/auth/login", json={"identifier": user.email, "password": "bad"})
    r = await client.post(
        f"{API}/auth/login", json={"identifier": user.email, "password": "Passw0rd!"}
    )
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "locked"


async def test_refresh_rotates_and_old_token_dies(
    client: httpx.AsyncClient, make_user: MakeUser
) -> None:
    user = await make_user()
    first = (
        await client.post(
            f"{API}/auth/login", json={"identifier": user.email, "password": "Passw0rd!"}
        )
    ).json()
    r = await client.post(f"{API}/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert r.status_code == 200
    assert r.json()["refresh_token"] != first["refresh_token"]
    again = await client.post(f"{API}/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert again.status_code == 401


async def test_logout_revokes_refresh(
    client: httpx.AsyncClient, make_user: MakeUser, db: AsyncSession
) -> None:
    user = await make_user()
    session = (
        await client.post(
            f"{API}/auth/login", json={"identifier": user.email, "password": "Passw0rd!"}
        )
    ).json()
    r = await client.post(f"{API}/auth/logout", json={"refresh_token": session["refresh_token"]})
    assert r.status_code == 204
    row = await db.scalar(select(RefreshToken).where(RefreshToken.user_id == user.id))
    assert row is not None and row.revoked_at is not None


async def test_me_and_missing_token(client: httpx.AsyncClient, owner: dict[str, str]) -> None:
    assert (await client.get(f"{API}/auth/me")).status_code == 401
    r = await client.get(f"{API}/auth/me", headers=owner)
    assert r.status_code == 200
    assert r.json()["role"] == "owner"


async def test_permissions_are_enforced(client: httpx.AsyncClient, waiter: dict[str, str]) -> None:
    r = await client.put(f"{API}/settings/prep_target_minutes", json={"value": 20}, headers=waiter)
    assert r.status_code == 403
    assert (await client.get(f"{API}/settings", headers=waiter)).status_code == 200


async def test_pin_login_on_registered_device(
    client: httpx.AsyncClient, owner: dict[str, str], make_user: MakeUser
) -> None:
    waiter = await make_user("waiter", pin="4821")
    device = (
        await client.post(
            f"{API}/devices", json={"name": "Counter 1", "kind": "counter"}, headers=owner
        )
    ).json()
    dev = {"X-Device-Token": device["token"]}

    users = (await client.get(f"{API}/auth/device-users", headers=dev)).json()
    assert [u["name"] for u in users] == [waiter.name]

    ok = await client.post(
        f"{API}/auth/pin-login", json={"user_id": str(waiter.id), "pin": "4821"}, headers=dev
    )
    assert ok.status_code == 200
    assert ok.json()["role"] == "waiter"
    bad = await client.post(
        f"{API}/auth/pin-login", json={"user_id": str(waiter.id), "pin": "1111"}, headers=dev
    )
    assert bad.status_code == 401
    no_dev = await client.post(
        f"{API}/auth/pin-login", json={"user_id": str(waiter.id), "pin": "4821"}
    )
    assert no_dev.status_code == 401


async def test_pin_login_rejects_user_from_another_outlet(
    client: httpx.AsyncClient, owner: dict[str, str], make_user: MakeUser, db: AsyncSession
) -> None:
    other = await identity.create_outlet(db, code="OTHER", name="Other")
    await db.commit()
    stranger = await make_user("waiter", pin="1357", outlets=[other.id])
    device = (
        await client.post(
            f"{API}/devices", json={"name": "Counter", "kind": "counter"}, headers=owner
        )
    ).json()
    r = await client.post(
        f"{API}/auth/pin-login",
        json={"user_id": str(stranger.id), "pin": "1357"},
        headers={"X-Device-Token": device["token"]},
    )
    assert r.status_code == 401


async def test_active_outlet_header(
    client: httpx.AsyncClient, make_user: MakeUser, login: Login, outlet: Outlet, db: AsyncSession
) -> None:
    second = await identity.create_outlet(db, code="SECOND", name="Second")
    await db.commit()
    user = await make_user("owner", outlets=[outlet.id, second.id])
    headers = await login(user, outlet_id=second.id)
    assert (await client.get(f"{API}/auth/me", headers=headers)).json()["active_outlet_id"] == str(
        second.id
    )
    stranger = {**headers, "X-Outlet-Id": str(uuid.uuid4())}
    assert (await client.get(f"{API}/auth/me", headers=stranger)).status_code == 403
