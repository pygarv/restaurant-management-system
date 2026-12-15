import asyncio
import uuid
from datetime import UTC, datetime, time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog import service
from app.catalog.models import MenuItem, PriceRule
from app.config import get_settings
from app.core import identity
from app.core.models import Outlet
from tests.conftest import Login, MakeUser

API = "/api/v1"
IST = ZoneInfo("Asia/Kolkata")
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


async def _category(client: httpx.AsyncClient, h: dict[str, str], name: str = "Mains") -> str:
    r = await client.post(f"{API}/categories", json={"name": name}, headers=h)
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def _item(
    client: httpx.AsyncClient, h: dict[str, str], cat: str, **extra: object
) -> dict[str, Any]:
    body = {"category_id": cat, "name": "Dal makhani", "price": 36000, **extra}
    r = await client.post(f"{API}/menu/items", json=body, headers=h)
    assert r.status_code == 201, r.text
    return dict(r.json())


def test_window_logic() -> None:
    assert service.in_window(time(12), None, None)
    assert service.in_window(time(12), time(8), time(15))
    assert not service.in_window(time(16), time(8), time(15))
    assert service.in_window(time(23, 30), time(22), time(2))  # past midnight
    assert service.in_window(time(1), time(22), time(2))
    assert not service.in_window(time(12), time(22), time(2))


async def test_item_with_variants_modifiers_and_station(
    client: httpx.AsyncClient, owner: dict[str, str]
) -> None:
    cat = await _category(client, owner)
    station = (await client.post(f"{API}/stations", json={"name": "Curry"}, headers=owner)).json()
    group = (
        await client.post(
            f"{API}/modifier-groups",
            json={
                "name": "Spice",
                "min_select": 1,
                "max_select": 1,
                "options": [{"name": "Mild"}, {"name": "Hot", "price_delta": 1000}],
            },
            headers=owner,
        )
    ).json()
    item = await _item(
        client,
        owner,
        cat,
        station_id=station["id"],
        tax_rate_bp=500,
        hsn_code="996331",
        variants=[
            {"name": "Half", "price": 20000},
            {"name": "Full", "price": 36000, "is_default": True},
        ],
        modifier_group_ids=[group["id"]],
        tags=["signature"],
        veg=True,
    )
    assert item["station_id"] == station["id"]
    assert [v["name"] for v in item["variants"]] == ["Half", "Full"]
    assert [o["name"] for o in item["modifier_groups"][0]["options"]] == ["Mild", "Hot"]
    assert item["orderable"] is True and item["effective_price"] == 36000


@pytest.mark.parametrize(
    "extra",
    [
        {"tax_rate_bp": 777},
        {"available_from": "10:00:00"},
        {
            "variants": [
                {"name": "A", "price": 1, "is_default": True},
                {"name": "B", "price": 2, "is_default": True},
            ]
        },
        {"variants": [{"name": "A", "price": 1}, {"name": "a", "price": 2}]},
        {"kind": "combo"},
        {"price": -5},
    ],
)
async def test_item_validation(
    client: httpx.AsyncClient, owner: dict[str, str], extra: dict[str, object]
) -> None:
    cat = await _category(client, owner)
    r = await client.post(
        f"{API}/menu/items",
        json={"category_id": cat, "name": "X", "price": 100, **extra},
        headers=owner,
    )
    assert r.status_code == 422


async def test_unknown_category_and_foreign_station(
    client: httpx.AsyncClient,
    owner: dict[str, str],
    db: AsyncSession,
    make_user: MakeUser,
    login: Login,
) -> None:
    cat = await _category(client, owner)
    bad = await client.post(
        f"{API}/menu/items",
        json={"category_id": str(uuid.uuid4()), "name": "X", "price": 1},
        headers=owner,
    )
    assert bad.status_code == 422
    other = await identity.create_outlet(db, code="OTHER", name="Other")
    await db.commit()
    stranger = await login(await make_user("owner", outlets=[other.id]))
    foreign_station = (
        await client.post(f"{API}/stations", json={"name": "Elsewhere"}, headers=stranger)
    ).json()
    r = await client.post(
        f"{API}/menu/items",
        json={"category_id": cat, "name": "X", "price": 1, "station_id": foreign_station["id"]},
        headers=owner,
    )
    assert r.status_code == 422


async def test_outlets_are_isolated(
    client: httpx.AsyncClient,
    owner: dict[str, str],
    db: AsyncSession,
    make_user: MakeUser,
    login: Login,
) -> None:
    item = await _item(client, owner, await _category(client, owner))
    other = await identity.create_outlet(db, code="OTHER", name="Other")
    await db.commit()
    stranger = await login(await make_user("owner", outlets=[other.id]))
    assert (await client.get(f"{API}/menu/items/{item['id']}", headers=stranger)).status_code == 404
    assert (await client.get(f"{API}/menu", headers=stranger)).json() == []
    assert (
        await client.patch(f"{API}/menu/items/{item['id']}", json={"price": 1}, headers=stranger)
    ).status_code == 404


async def test_update_syncs_variants_without_losing_ids(
    client: httpx.AsyncClient, owner: dict[str, str]
) -> None:
    cat = await _category(client, owner)
    item = await _item(
        client,
        owner,
        cat,
        variants=[{"name": "Half", "price": 100}, {"name": "Full", "price": 200}],
    )
    half = item["variants"][0]["id"]
    r = await client.patch(
        f"{API}/menu/items/{item['id']}",
        json={
            "variants": [
                {"id": half, "name": "Half", "price": 120},
                {"name": "Family", "price": 400},
            ]
        },
        headers=owner,
    )
    names = {v["name"]: v for v in r.json()["variants"]}
    assert set(names) == {"Half", "Family"}
    assert names["Half"]["id"] == half and names["Half"]["price"] == 120


async def test_combo_needs_dish_components(
    client: httpx.AsyncClient, owner: dict[str, str]
) -> None:
    cat = await _category(client, owner)
    dish = await _item(client, owner, cat, name="Naan", price=7000)
    combo = await _item(
        client,
        owner,
        cat,
        name="Thali",
        price=40000,
        kind="combo",
        components=[{"item_id": dish["id"], "quantity": 2}],
    )
    assert combo["components"] == [{"item_id": dish["id"], "name": "Naan", "quantity": 2}]
    nested = await client.post(
        f"{API}/menu/items",
        json={
            "category_id": cat,
            "name": "Mega",
            "price": 1,
            "kind": "combo",
            "components": [{"item_id": combo["id"]}],
        },
        headers=owner,
    )
    assert nested.status_code == 422


async def test_permissions(
    client: httpx.AsyncClient,
    owner: dict[str, str],
    waiter: dict[str, str],
    make_user: MakeUser,
    login: Login,
) -> None:
    cat = await _category(client, owner)
    item = await _item(client, owner, cat)
    assert (await client.get(f"{API}/menu", headers=waiter)).status_code == 200
    assert (
        await client.post(f"{API}/categories", json={"name": "x"}, headers=waiter)
    ).status_code == 403
    assert (
        await client.patch(f"{API}/menu/items/{item['id']}", json={"price": 1}, headers=waiter)
    ).status_code == 403
    kitchen = await login(await make_user("kitchen"))
    r = await client.put(
        f"{API}/menu/items/{item['id']}/availability", json={"available": False}, headers=kitchen
    )
    assert r.status_code == 200 and r.json()["unavailable_reason"] == "sold_out"
    assert (
        await client.patch(f"{API}/menu/items/{item['id']}", json={"price": 1}, headers=kitchen)
    ).status_code == 403


async def test_menu_tree_hides_inactive_and_reports_reasons(
    client: httpx.AsyncClient, owner: dict[str, str], db: AsyncSession, outlet: Outlet
) -> None:
    cat = await _category(client, owner)
    a = await _item(client, owner, cat, name="A")
    b = await _item(client, owner, cat, name="B")
    c = await _item(
        client, owner, cat, name="C", available_from="12:00:00", available_to="15:00:00"
    )
    await client.patch(f"{API}/menu/items/{b['id']}", json={"active": False}, headers=owner)
    row = await db.get(MenuItem, uuid.UUID(a["id"]))
    assert row is not None
    row.stock_blocked = True
    await db.commit()

    noon = datetime(2026, 12, 16, 7, 0, tzinfo=UTC)  # 12:30 IST
    evening = datetime(2026, 12, 16, 14, 0, tzinfo=UTC)  # 19:30 IST
    tree = await service.menu_tree(db, outlet.id, at=noon)
    by_name = {i.name: i for i in tree[0].items}
    assert set(by_name) == {"A", "C"}
    assert by_name["A"].unavailable_reason == "out_of_stock"
    assert by_name["C"].orderable
    late = {i.name: i for i in (await service.menu_tree(db, outlet.id, at=evening))[0].items}
    assert late["C"].unavailable_reason == "not_served_now"
    everything = await client.get(f"{API}/menu", params={"include_inactive": True}, headers=owner)
    assert {i["name"] for i in everything.json()[0]["items"]} == {"A", "B", "C"}
    assert c["id"]


async def test_price_rules_pick_the_most_specific(
    client: httpx.AsyncClient, owner: dict[str, str], db: AsyncSession, outlet: Outlet
) -> None:
    cat = await _category(client, owner)
    item = await _item(client, owner, cat, price=10000, variants=[{"name": "Full", "price": 10000}])
    variant = item["variants"][0]["id"]
    happy = {
        "item_id": item["id"],
        "label": "Happy hour",
        "days": [0, 1, 2, 3, 4],
        "start_time": "16:00:00",
        "end_time": "19:00:00",
        "price": 8000,
    }
    takeaway = {"item_id": item["id"], "channel": "takeaway", "price": 9500}
    for body in (happy, takeaway):
        assert (
            await client.post(f"{API}/price-rules", json=body, headers=owner)
        ).status_code == 201

    row = await db.get(MenuItem, uuid.UUID(item["id"]))
    assert row is not None
    rules = list((await db.scalars(select(PriceRule))).all())
    tuesday_5pm = datetime(2026, 12, 15, 17, 0, tzinfo=IST)
    tuesday_9pm = datetime(2026, 12, 15, 21, 0, tzinfo=IST)
    saturday_5pm = datetime(2026, 12, 19, 17, 0, tzinfo=IST)
    assert service.effective_price(10000, None, rules, "dine_in", tuesday_5pm) == 8000
    assert service.effective_price(10000, None, rules, "dine_in", tuesday_9pm) == 10000
    assert service.effective_price(10000, None, rules, "dine_in", saturday_5pm) == 10000
    assert service.effective_price(10000, None, rules, "takeaway", tuesday_9pm) == 9500
    # the happy hour rule is more specific than the channel rule at 5 pm on a weekday
    assert service.effective_price(10000, None, rules, "takeaway", tuesday_5pm) == 8000
    assert service.effective_price(10000, uuid.UUID(variant), rules, "dine_in", tuesday_5pm) == 8000

    wrong_variant = await client.post(
        f"{API}/price-rules",
        json={"item_id": item["id"], "variant_id": str(uuid.uuid4()), "price": 1},
        headers=owner,
    )
    assert wrong_variant.status_code == 422
    rule_id = (await client.get(f"{API}/price-rules", headers=owner)).json()[0]["id"]
    assert (await client.delete(f"{API}/price-rules/{rule_id}", headers=owner)).status_code == 204
    assert len((await client.get(f"{API}/price-rules", headers=owner)).json()) == 1
    assert outlet.id


async def test_modifier_group_rules(client: httpx.AsyncClient, owner: dict[str, str]) -> None:
    bad = await client.post(
        f"{API}/modifier-groups",
        json={"name": "X", "min_select": 3, "max_select": 3, "options": [{"name": "a"}]},
        headers=owner,
    )
    assert bad.status_code == 422
    group = (
        await client.post(
            f"{API}/modifier-groups",
            json={
                "name": "Extras",
                "max_select": 2,
                "options": [{"name": "Cheese", "price_delta": 2000}],
            },
            headers=owner,
        )
    ).json()
    r = await client.patch(
        f"{API}/modifier-groups/{group['id']}",
        json={"options": [{"name": "Butter"}]},
        headers=owner,
    )
    assert [o["name"] for o in r.json()["options"]] == ["Butter"]
    assert len((await client.get(f"{API}/modifier-groups", headers=owner)).json()) == 1


async def test_image_upload(
    client: httpx.AsyncClient,
    owner: dict[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "media_dir", str(tmp_path))
    item = await _item(client, owner, await _category(client, owner))
    ok = await client.post(
        f"{API}/menu/items/{item['id']}/image",
        files={"file": ("x.png", PNG, "image/png")},
        headers=owner,
    )
    assert ok.status_code == 200
    url = ok.json()["image_url"]
    assert url.endswith(".png")
    assert len(await asyncio.to_thread(lambda: list(tmp_path.rglob("*.png")))) == 1
    bad = await client.post(
        f"{API}/menu/items/{item['id']}/image",
        files={"file": ("x.exe", b"MZ" + b"0" * 10, "image/png")},
        headers=owner,
    )
    assert bad.status_code == 422
    big = await client.post(
        f"{API}/menu/items/{item['id']}/image",
        files={"file": ("x.png", PNG + b"0" * (2 * 1024 * 1024), "image/png")},
        headers=owner,
    )
    assert big.status_code == 422
