from datetime import date
from typing import Any

import httpx

from tests.test_orders import API, Headers, Setup, setup_floor


async def ingredient(
    client: httpx.AsyncClient, h: Headers, name: str, unit: str = "g", **extra: Any
) -> dict[str, Any]:
    r = await client.post(
        f"{API}/ingredients", json={"name": name, "unit": unit, **extra}, headers=h
    )
    assert r.status_code == 201, r.text
    out: dict[str, Any] = r.json()
    return out


async def stock(
    client: httpx.AsyncClient, h: Headers, ing: dict[str, Any], qty: float, cost: int
) -> None:
    r = await client.post(
        f"{API}/purchases",
        json={"lines": [{"ingredient_id": ing["id"], "quantity": qty, "cost": cost}]},
        headers=h,
    )
    assert r.status_code == 201, r.text


async def level(client: httpx.AsyncClient, h: Headers, ing: dict[str, Any]) -> float:
    rows = (await client.get(f"{API}/ingredients", headers=h)).json()
    return float(next(r["stock"] for r in rows if r["id"] == ing["id"]))


async def put_recipe(
    client: httpx.AsyncClient, h: Headers, item_id: str, lines: list[dict[str, Any]]
) -> dict[str, Any]:
    r = await client.put(f"{API}/menu/items/{item_id}/recipe", json={"lines": lines}, headers=h)
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


async def order(
    client: httpx.AsyncClient,
    h: Headers,
    st: Setup,
    item: dict[str, Any],
    qty: int = 1,
    **line: Any,
) -> dict[str, Any]:
    r = await client.post(
        f"{API}/orders",
        json={
            "table_id": st.table["id"],
            "items": [{"item_id": item["id"], "quantity": qty, **line}],
        },
        headers=h,
    )
    assert r.status_code == 201, r.text
    out: dict[str, Any] = r.json()
    return out


async def test_purchase_sets_weighted_average_cost(
    client: httpx.AsyncClient, owner: Headers
) -> None:
    flour = await ingredient(client, owner, "Flour")
    await stock(client, owner, flour, 1000, 4000)  # 4 paise per g
    await stock(client, owner, flour, 1000, 6000)  # 6 paise per g
    rows = (await client.get(f"{API}/ingredients", headers=owner)).json()
    assert rows[0]["stock"] == 2000 and rows[0]["unit_cost"] == 5.0
    moves = (await client.get(f"{API}/inventory/movements", headers=owner)).json()
    assert [m["reason"] for m in moves] == ["purchase", "purchase"]
    assert moves[0]["balance_after"] == 2000


async def test_permissions(client: httpx.AsyncClient, owner: Headers, waiter: Headers) -> None:
    assert (await client.get(f"{API}/ingredients", headers=waiter)).status_code == 403
    r = await client.post(f"{API}/ingredients", json={"name": "x", "unit": "g"}, headers=waiter)
    assert r.status_code == 403


async def test_order_deducts_by_variant_and_cancel_restores(
    client: httpx.AsyncClient, owner: Headers
) -> None:
    st = await setup_floor(client, owner)
    lentils = await ingredient(client, owner, "Black lentils")
    await stock(client, owner, lentils, 5000, 50000)
    half = next(v for v in st.dal["variants"] if v["name"] == "Half")
    full = next(v for v in st.dal["variants"] if v["name"] == "Full")
    await put_recipe(
        client,
        owner,
        st.dal["id"],
        [
            {"ingredient_id": lentils["id"], "quantity": 100, "variant_id": half["id"]},
            {"ingredient_id": lentils["id"], "quantity": 200, "variant_id": full["id"]},
        ],
    )
    placed = await order(client, owner, st, st.dal, 2, variant_id=half["id"])
    assert await level(client, owner, lentils) == 4800
    placed_full = await order(client, owner, st, st.dal, 1, variant_id=full["id"])
    assert await level(client, owner, lentils) == 4600
    await client.post(
        f"{API}/order-items/{placed['items'][0]['id']}/cancel", json={"reason": "x"}, headers=owner
    )
    assert await level(client, owner, lentils) == 4800
    moves = (
        await client.get(
            f"{API}/inventory/movements", params={"ingredient_id": lentils["id"]}, headers=owner
        )
    ).json()
    assert [m["reason"] for m in moves[:3]] == ["sale_reversal", "sale", "sale"]
    _ = placed_full


async def test_prepared_ingredient_expands_to_raw(
    client: httpx.AsyncClient, owner: Headers
) -> None:
    st = await setup_floor(client, owner)
    tomato = await ingredient(client, owner, "Tomato")
    butter = await ingredient(client, owner, "Butter")
    gravy = await ingredient(client, owner, "Makhani gravy", kind="prepared", yield_qty=1000)
    for ing, qty in ((tomato, 10000), (butter, 2000)):
        await stock(client, owner, ing, qty, 10000)
    r = await client.put(
        f"{API}/ingredients/{gravy['id']}/recipe",
        json={
            "lines": [
                {"ingredient_id": tomato["id"], "quantity": 800},
                {"ingredient_id": butter["id"], "quantity": 100},
            ]
        },
        headers=owner,
    )
    assert r.status_code == 200
    await put_recipe(
        client, owner, st.naan["id"], [{"ingredient_id": gravy["id"], "quantity": 250}]
    )
    await order(client, owner, st, st.naan, 2)
    # 2 portions x 250 g of gravy = 500 g, which is half a batch
    assert await level(client, owner, tomato) == 10000 - 400
    assert await level(client, owner, butter) == 2000 - 50
    # a prepared ingredient is not stocked
    bad = await client.post(
        f"{API}/ingredients/{gravy['id']}/adjust", json={"delta": 5, "note": "x"}, headers=owner
    )
    assert bad.status_code == 422


async def test_recipe_validation_and_cycles(client: httpx.AsyncClient, owner: Headers) -> None:
    a = await ingredient(client, owner, "Base A", kind="prepared")
    b = await ingredient(client, owner, "Base B", kind="prepared")
    raw = await ingredient(client, owner, "Salt")
    ok = await client.put(
        f"{API}/ingredients/{a['id']}/recipe",
        json={
            "lines": [
                {"ingredient_id": b["id"], "quantity": 1},
                {"ingredient_id": raw["id"], "quantity": 2},
            ]
        },
        headers=owner,
    )
    assert ok.status_code == 200
    loop = await client.put(
        f"{API}/ingredients/{b['id']}/recipe",
        json={"lines": [{"ingredient_id": a["id"], "quantity": 1}]},
        headers=owner,
    )
    assert loop.status_code == 422
    selfref = await client.put(
        f"{API}/ingredients/{a['id']}/recipe",
        json={"lines": [{"ingredient_id": a["id"], "quantity": 1}]},
        headers=owner,
    )
    assert selfref.status_code == 422
    not_prepared = await client.put(
        f"{API}/ingredients/{raw['id']}/recipe", json={"lines": []}, headers=owner
    )
    assert not_prepared.status_code == 409


async def test_deduct_on_served_setting(client: httpx.AsyncClient, owner: Headers) -> None:
    st = await setup_floor(client, owner)
    flour = await ingredient(client, owner, "Flour")
    await stock(client, owner, flour, 1000, 4000)
    await put_recipe(client, owner, st.naan["id"], [{"ingredient_id": flour["id"], "quantity": 80}])
    await client.put(f"{API}/settings/inventory.deduct_on", json={"value": "served"}, headers=owner)
    placed = await order(client, owner, st, st.naan, 2)
    assert await level(client, owner, flour) == 1000
    item_id = placed["items"][0]["id"]
    for status in ("preparing", "ready", "served"):
        await client.post(
            f"{API}/order-items/{item_id}/status", json={"status": status}, headers=owner
        )
    assert await level(client, owner, flour) == 840
    # a dish without a recipe takes nothing from stock
    await order(client, owner, st, st.dal)
    assert await level(client, owner, flour) == 840


async def test_dish_sells_out_and_returns_with_stock(
    client: httpx.AsyncClient, owner: Headers
) -> None:
    st = await setup_floor(client, owner)
    flour = await ingredient(client, owner, "Flour", low_threshold=100)
    await stock(client, owner, flour, 300, 1200)
    await put_recipe(
        client, owner, st.naan["id"], [{"ingredient_id": flour["id"], "quantity": 100}]
    )
    await order(client, owner, st, st.naan, 2)  # 100 g left: one more portion
    assert (
        await client.get(f"{API}/ingredients", params={"low_only": True}, headers=owner)
    ).json()[0]["name"] == "Flour"
    await order(client, owner, st, st.naan, 1)  # 0 left
    r = await client.post(
        f"{API}/guest/orders", json={"items": [{"item_id": st.naan["id"]}]}, headers=st.guest
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "out_of_stock"
    await stock(client, owner, flour, 500, 2000)
    again = await client.post(
        f"{API}/guest/orders", json={"items": [{"item_id": st.naan["id"]}]}, headers=st.guest
    )
    assert again.status_code == 201


async def test_auto_sold_out_can_be_switched_off(client: httpx.AsyncClient, owner: Headers) -> None:
    st = await setup_floor(client, owner)
    flour = await ingredient(client, owner, "Flour")
    await stock(client, owner, flour, 50, 200)
    await client.put(f"{API}/flags/auto_sold_out", json={"enabled": False}, headers=owner)
    await put_recipe(
        client, owner, st.naan["id"], [{"ingredient_id": flour["id"], "quantity": 100}]
    )
    await order(client, owner, st, st.naan)
    assert await level(client, owner, flour) == -50  # stock can go negative; nothing is blocked
    r = await client.post(
        f"{API}/guest/orders", json={"items": [{"item_id": st.naan["id"]}]}, headers=st.guest
    )
    assert r.status_code == 201


async def test_a_dish_with_sizes_is_sold_out_only_when_every_size_is_short(
    client: httpx.AsyncClient, owner: Headers
) -> None:
    st = await setup_floor(client, owner)
    lentils = await ingredient(client, owner, "Lentils")
    await stock(client, owner, lentils, 150, 1500)
    half = next(v for v in st.dal["variants"] if v["name"] == "Half")
    full = next(v for v in st.dal["variants"] if v["name"] == "Full")
    await put_recipe(
        client,
        owner,
        st.dal["id"],
        [
            {"ingredient_id": lentils["id"], "quantity": 100, "variant_id": half["id"]},
            {"ingredient_id": lentils["id"], "quantity": 200, "variant_id": full["id"]},
        ],
    )
    half_ok = await client.post(
        f"{API}/guest/orders",
        json={"items": [{"item_id": st.dal["id"], "variant_id": half["id"]}]},
        headers=st.guest,
    )
    assert half_ok.status_code == 201  # only 50 g left, so now both sizes are short
    blocked = await client.post(
        f"{API}/guest/orders",
        json={"items": [{"item_id": st.dal["id"], "variant_id": half["id"]}]},
        headers=st.guest,
    )
    assert blocked.status_code == 422


async def test_wastage_adjust_and_count(client: httpx.AsyncClient, owner: Headers) -> None:
    milk = await ingredient(client, owner, "Milk", "ml")
    zero = await client.post(
        f"{API}/ingredients/{milk['id']}/adjust", json={"delta": 0, "note": "x"}, headers=owner
    )
    assert zero.status_code == 422
    await client.post(
        f"{API}/ingredients/{milk['id']}/adjust",
        json={"delta": 5000, "note": "Opening"},
        headers=owner,
    )
    w = await client.post(
        f"{API}/inventory/wastage",
        json={"ingredient_id": milk["id"], "quantity": 300, "reason": "Spoiled"},
        headers=owner,
    )
    assert w.json()["stock"] == 4700
    counted = await client.post(
        f"{API}/inventory/counts",
        json={"lines": [{"ingredient_id": milk["id"], "counted": 4500}]},
        headers=owner,
    )
    row = counted.json()[0]
    assert row["expected"] == 4700 and row["variance"] == -200
    assert await level(client, owner, milk) == 4500
    reasons = [
        m["reason"] for m in (await client.get(f"{API}/inventory/movements", headers=owner)).json()
    ]
    assert reasons == ["count_adjust", "wastage", "adjust"]
    dup = await client.post(
        f"{API}/inventory/counts",
        json={
            "lines": [
                {"ingredient_id": milk["id"], "counted": 1},
                {"ingredient_id": milk["id"], "counted": 2},
            ]
        },
        headers=owner,
    )
    assert dup.status_code == 422


async def test_food_cost_and_consumption(client: httpx.AsyncClient, owner: Headers) -> None:
    st = await setup_floor(client, owner)
    flour = await ingredient(client, owner, "Flour")
    await stock(client, owner, flour, 1000, 5000)  # 5 paise per gram
    await put_recipe(
        client, owner, st.naan["id"], [{"ingredient_id": flour["id"], "quantity": 100}]
    )
    rows = (await client.get(f"{API}/inventory/food-cost", headers=owner)).json()
    assert rows == [
        {
            "item_id": st.naan["id"],
            "name": "Butter Naan",
            "price": 6000,
            "cost": 500.0,
            "margin_percent": 91.7,
        }
    ]
    await order(client, owner, st, st.naan, 2)
    await client.post(
        f"{API}/inventory/wastage",
        json={"ingredient_id": flour["id"], "quantity": 50, "reason": "Dropped"},
        headers=owner,
    )
    today = date.today().isoformat()
    report = (
        await client.get(
            f"{API}/inventory/consumption", params={"start": today, "end": today}, headers=owner
        )
    ).json()
    assert report[0]["used"] == 200 and report[0]["wasted"] == 50 and report[0]["cost"] == 1250.0
    bad = await client.get(
        f"{API}/inventory/consumption",
        params={"start": "2026-12-02", "end": "2026-12-01"},
        headers=owner,
    )
    assert bad.status_code == 422


async def test_suppliers_and_purchase_list(client: httpx.AsyncClient, owner: Headers) -> None:
    sup = (
        await client.post(f"{API}/suppliers", json={"name": "Sharma Traders"}, headers=owner)
    ).json()
    flour = await ingredient(client, owner, "Flour", supplier_id=sup["id"])
    r = await client.post(
        f"{API}/purchases",
        json={
            "supplier_id": sup["id"],
            "invoice_no": "ST-17",
            "lines": [{"ingredient_id": flour["id"], "quantity": 25000, "cost": 100000}],
        },
        headers=owner,
    )
    assert r.json()["total"] == 100000
    listed = (await client.get(f"{API}/purchases", headers=owner)).json()
    assert listed[0]["invoice_no"] == "ST-17" and listed[0]["lines"][0]["quantity"] == 25000
    missing = await client.post(
        f"{API}/purchases",
        json={
            "lines": [
                {"ingredient_id": "00000000-0000-0000-0000-000000000001", "quantity": 1, "cost": 1}
            ]
        },
        headers=owner,
    )
    assert missing.status_code == 422
    patched = await client.patch(
        f"{API}/suppliers/{sup['id']}", json={"active": False}, headers=owner
    )
    assert patched.json()["active"] is False
