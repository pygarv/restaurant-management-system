import httpx

from tests.conftest import Login, MakeUser

API = "/api/v1"


async def test_settings_defaults_and_update(
    client: httpx.AsyncClient, owner: dict[str, str]
) -> None:
    settings = (await client.get(f"{API}/settings", headers=owner)).json()
    assert settings["prep_target_minutes"] == 15
    r = await client.put(f"{API}/settings/prep_target_minutes", json={"value": 20}, headers=owner)
    assert r.json()["prep_target_minutes"] == 20


async def test_settings_validation(client: httpx.AsyncClient, owner: dict[str, str]) -> None:
    unknown = await client.put(f"{API}/settings/nope", json={"value": 1}, headers=owner)
    assert unknown.status_code == 422
    wrong = await client.put(
        f"{API}/settings/prep_target_minutes", json={"value": "slow"}, headers=owner
    )
    assert wrong.status_code == 422
    flag_as_number = await client.put(
        f"{API}/settings/auto_accept_orders", json={"value": 1}, headers=owner
    )
    assert flag_as_number.status_code == 422


async def test_flags(client: httpx.AsyncClient, owner: dict[str, str]) -> None:
    flags = (await client.get(f"{API}/flags", headers=owner)).json()
    assert flags["reservations"] is True and flags["takeaway_delivery"] is False
    r = await client.put(f"{API}/flags/reservations", json={"enabled": False}, headers=owner)
    assert r.json()["reservations"] is False
    assert (
        await client.put(f"{API}/flags/unknown", json={"enabled": True}, headers=owner)
    ).status_code == 422


async def test_changes_are_audited(client: httpx.AsyncClient, owner: dict[str, str]) -> None:
    await client.put(f"{API}/settings/prep_target_minutes", json={"value": 25}, headers=owner)
    await client.put(f"{API}/flags/loyalty", json={"enabled": False}, headers=owner)
    log = (await client.get(f"{API}/audit-log", headers=owner)).json()
    assert {e["action"] for e in log} == {"setting.update", "flag.update"}
    filtered = (
        await client.get(f"{API}/audit-log", params={"entity": "flag"}, headers=owner)
    ).json()
    assert [e["entity_id"] for e in filtered] == ["loyalty"]


async def test_outlet_create_and_update(
    client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    user = await make_user("owner")
    headers = await login(user)
    r = await client.post(
        f"{API}/outlets",
        json={
            "code": "ROOF",
            "name": "Tadka Rooftop",
            "gstin": "07AAACT1234A1Z5",
            "state_code": "07",
        },
        headers=headers,
    )
    assert r.status_code == 201
    outlet_id = r.json()["id"]
    bad = await client.post(f"{API}/outlets", json={"code": "X!", "name": "Bad"}, headers=headers)
    assert bad.status_code == 422
    # access to the new outlet starts with the next sign-in, because tokens carry the outlet list
    assert (
        await client.patch(f"{API}/outlets/{outlet_id}", json={"name": "x"}, headers=headers)
    ).status_code == 404
    headers = await login(user)
    upd = await client.patch(
        f"{API}/outlets/{outlet_id}", json={"name": "Rooftop"}, headers=headers
    )
    assert upd.json()["name"] == "Rooftop"
    assert len((await client.get(f"{API}/outlets", headers=headers)).json()) == 2


async def test_device_register_list_deactivate(
    client: httpx.AsyncClient, owner: dict[str, str]
) -> None:
    made = (
        await client.post(f"{API}/devices", json={"name": "KDS", "kind": "kds"}, headers=owner)
    ).json()
    assert len(made["token"]) > 20
    listed = (await client.get(f"{API}/devices", headers=owner)).json()
    assert "token" not in listed[0]
    assert (await client.delete(f"{API}/devices/{made['id']}", headers=owner)).status_code == 204
    r = await client.get(f"{API}/auth/device-users", headers={"X-Device-Token": made["token"]})
    assert r.status_code == 401
    bad_kind = await client.post(
        f"{API}/devices", json={"name": "X", "kind": "toaster"}, headers=owner
    )
    assert bad_kind.status_code == 422


async def test_roles_and_permissions_listing(
    client: httpx.AsyncClient, owner: dict[str, str], make_user: MakeUser
) -> None:
    roles = {r["name"] for r in (await client.get(f"{API}/roles", headers=owner)).json()}
    assert roles == {"owner", "manager", "cashier", "waiter", "kitchen"}
    perms = (await client.get(f"{API}/permissions", headers=owner)).json()
    assert "billing.refund" in perms


async def test_health_and_error_envelope(client: httpx.AsyncClient) -> None:
    assert (await client.get("/healthz")).json() == {"status": "ok"}
    assert (await client.get("/readyz")).json() == {"status": "ready"}
    r = await client.post(f"{API}/auth/login", json={"identifier": "x"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "invalid"
