"""Demo data: a Delhi-style North Indian restaurant called Tadka House.

Everything goes in through the public API, so the demo also proves the API works. Run it with
`python -m app.cli seed-demo`.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any

import httpx
from sqlalchemy import update

from app.customers.models import Customer
from app.db import get_sessionmaker, utcnow

API = "/api/v1"
Headers = dict[str, str]
Json = dict[str, Any]

STATIONS = ["Tandoor", "Curry", "Cold Station", "Beverages"]
SECTIONS = [("Main Hall", 6, 4), ("Family Zone", 4, 6), ("Terrace", 4, 2)]
DEMO_PASSWORD = "Demo@1234"

# category -> station -> items. An item is (name, rupees, veg, extra) where extra may hold
# "variants" as (name, rupees) pairs, a "tax" slab in basis points and "desc".
MENU: dict[str, tuple[str, list[tuple[str, int, bool, Json]]]] = {
    "Starters": (
        "Tandoor",
        [
            (
                "Paneer Tikka",
                320,
                True,
                {"desc": "Cottage cheese marinated in spiced curd, charred in the tandoor"},
            ),
            ("Hara Bhara Kebab", 260, True, {}),
            ("Veg Seekh Kebab", 280, True, {}),
            ("Dahi Ke Kebab", 290, True, {}),
            ("Chicken Tikka", 360, False, {"desc": "Boneless chicken, yoghurt and ajwain"}),
            ("Mutton Seekh Kebab", 420, False, {}),
        ],
    ),
    "Veg Mains": (
        "Curry",
        [
            (
                "Dal Makhani",
                290,
                True,
                {
                    "variants": [("Half", 190), ("Full", 290)],
                    "spice": True,
                    "desc": "Black lentils slow-cooked overnight with butter and cream",
                },
            ),
            ("Dal Tadka", 230, True, {"variants": [("Half", 150), ("Full", 230)], "spice": True}),
            ("Paneer Butter Masala", 340, True, {"spice": True}),
            ("Kadhai Paneer", 330, True, {"spice": True}),
            ("Shahi Paneer", 350, True, {}),
            ("Palak Paneer", 330, True, {"spice": True}),
            ("Chole Bhature", 220, True, {"spice": True}),
            ("Rajma Chawal", 200, True, {}),
            ("Mix Veg", 260, True, {"spice": True}),
        ],
    ),
    "Non-Veg Mains": (
        "Curry",
        [
            (
                "Butter Chicken",
                560,
                False,
                {
                    "variants": [("Half", 360), ("Full", 560)],
                    "desc": "Tandoori chicken in a tomato and butter gravy",
                },
            ),
            ("Chicken Curry", 400, False, {"spice": True}),
            ("Mutton Rogan Josh", 520, False, {"spice": True}),
            ("Egg Curry", 240, False, {"spice": True}),
        ],
    ),
    "Breads": (
        "Tandoor",
        [
            ("Tandoori Roti", 25, True, {}),
            ("Butter Naan", 60, True, {"extras": True}),
            ("Garlic Naan", 75, True, {"extras": True}),
            ("Laccha Paratha", 55, True, {}),
            ("Missi Roti", 45, True, {}),
            ("Amritsari Kulcha", 80, True, {"extras": True}),
        ],
    ),
    "Rice and Biryani": (
        "Curry",
        [
            ("Jeera Rice", 140, True, {}),
            ("Steamed Rice", 120, True, {}),
            ("Veg Biryani", 260, True, {}),
            ("Chicken Biryani", 340, False, {}),
        ],
    ),
    "Sides": (
        "Cold Station",
        [
            ("Boondi Raita", 90, True, {}),
            ("Mix Raita", 100, True, {}),
            ("Green Salad", 90, True, {}),
            ("Roasted Papad", 40, True, {}),
        ],
    ),
    "Desserts": (
        "Cold Station",
        [
            ("Gulab Jamun", 100, True, {"desc": "Two pieces, served warm"}),
            ("Rasmalai", 140, True, {}),
            ("Gajar Ka Halwa", 150, True, {}),
            ("Kulfi Falooda", 160, True, {}),
        ],
    ),
    "Beverages": (
        "Beverages",
        [
            ("Masala Chai", 50, True, {}),
            ("Sweet Lassi", 90, True, {}),
            ("Salted Lassi", 80, True, {}),
            ("Mango Lassi", 110, True, {}),
            ("Fresh Lime Soda", 80, True, {}),
            ("Jaljeera", 70, True, {}),
            ("Cold Coffee", 120, True, {}),
            ("Soft Drink", 60, True, {"tax": 1800}),
        ],
    ),
}

# name, unit, quantity bought, rupees paid, low-stock level
INGREDIENTS: list[tuple[str, str, float, int, float]] = [
    ("Paneer", "g", 10000, 4000, 2000),
    ("Chicken", "g", 15000, 3000, 3000),
    ("Mutton", "g", 6000, 3600, 1500),
    ("Black lentils", "g", 8000, 1000, 1500),
    ("Toor dal", "g", 8000, 900, 1500),
    ("Rajma", "g", 5000, 600, 1000),
    ("Chole", "g", 5000, 500, 1000),
    ("Basmati rice", "g", 20000, 2400, 3000),
    ("Atta", "g", 30000, 1200, 5000),
    ("Maida", "g", 20000, 800, 3000),
    ("Butter", "g", 5000, 2500, 800),
    ("Cream", "ml", 5000, 1500, 800),
    ("Milk", "ml", 30000, 1800, 5000),
    ("Curd", "g", 20000, 1000, 3000),
    ("Tomato", "g", 15000, 600, 3000),
    ("Onion", "g", 20000, 500, 3000),
    ("Spice mix", "g", 3000, 900, 500),
    ("Cooking oil", "ml", 15000, 2250, 2500),
    ("Tea leaves", "g", 1000, 500, 200),
    ("Sugar", "g", 10000, 450, 1500),
    ("Eggs", "pc", 120, 840, 30),
    ("Soft drink bottle", "pc", 120, 2400, 24),
    ("Lemon", "pc", 100, 400, 20),
]

# item -> lines of (ingredient, quantity). Items with variants give one list per variant.
RECIPES: dict[str, list[tuple[str, float]] | dict[str, list[tuple[str, float]]]] = {
    "Paneer Tikka": [("Paneer", 150), ("Curd", 40), ("Spice mix", 10), ("Cooking oil", 10)],
    "Chicken Tikka": [("Chicken", 200), ("Curd", 40), ("Spice mix", 10)],
    "Dal Makhani": {
        "Half": [
            ("Black lentils", 50),
            ("Butter", 10),
            ("Cream", 20),
            ("Tomato", 50),
            ("Spice mix", 5),
        ],
        "Full": [
            ("Black lentils", 100),
            ("Butter", 20),
            ("Cream", 40),
            ("Tomato", 100),
            ("Spice mix", 8),
        ],
    },
    "Dal Tadka": {
        "Half": [("Toor dal", 50), ("Onion", 30), ("Tomato", 40), ("Cooking oil", 10)],
        "Full": [("Toor dal", 100), ("Onion", 60), ("Tomato", 80), ("Cooking oil", 18)],
    },
    "Paneer Butter Masala": [
        ("Paneer", 150),
        ("Butter", 20),
        ("Cream", 30),
        ("Tomato", 120),
        ("Spice mix", 8),
    ],
    "Butter Chicken": {
        "Half": [
            ("Chicken", 150),
            ("Butter", 15),
            ("Cream", 25),
            ("Tomato", 100),
            ("Spice mix", 6),
        ],
        "Full": [
            ("Chicken", 300),
            ("Butter", 30),
            ("Cream", 50),
            ("Tomato", 200),
            ("Spice mix", 10),
        ],
    },
    "Butter Naan": [("Maida", 90), ("Butter", 8), ("Curd", 15), ("Milk", 20)],
    "Tandoori Roti": [("Atta", 70)],
    "Jeera Rice": [("Basmati rice", 100), ("Cooking oil", 8)],
    "Chicken Biryani": [
        ("Basmati rice", 150),
        ("Chicken", 180),
        ("Onion", 60),
        ("Cooking oil", 20),
    ],
    "Rajma Chawal": [("Rajma", 80), ("Basmati rice", 100), ("Onion", 40), ("Tomato", 60)],
    "Chole Bhature": [("Chole", 120), ("Maida", 120), ("Cooking oil", 40)],
    "Egg Curry": [("Eggs", 2), ("Onion", 80), ("Tomato", 80), ("Cooking oil", 15)],
    "Masala Chai": [("Milk", 100), ("Tea leaves", 3), ("Sugar", 10)],
    "Sweet Lassi": [("Curd", 150), ("Sugar", 25), ("Milk", 50)],
    "Fresh Lime Soda": [("Lemon", 1), ("Sugar", 15)],
    "Soft Drink": [("Soft drink bottle", 1)],
}

STAFF: list[tuple[str, str, str, str, int, bool]] = [
    # name, role, email, pin, monthly pay in rupees, shares tips
    ("Priya Sharma", "manager", "priya@tadkahouse.example", "1111", 40000, False),
    ("Rohit Verma", "cashier", "rohit@tadkahouse.example", "2222", 24000, False),
    ("Amit Singh", "waiter", "amit@tadkahouse.example", "3333", 18000, True),
    ("Neha Gupta", "waiter", "neha@tadkahouse.example", "4444", 18000, True),
    ("Imran Khan", "waiter", "imran@tadkahouse.example", "5555", 17000, True),
    ("Sunil Kumar", "kitchen", "sunil@tadkahouse.example", "6666", 26000, False),
]

# name, phone, visits, days since last visit, spend rupees, birthday offset in days, tags
CUSTOMERS: list[tuple[str, str, int, int, int, int | None, list[str]]] = [
    ("Asha Mehra", "90000 00101", 9, 6, 7200, None, ["regular"]),
    ("Vikram Malhotra", "90000 00102", 5, 21, 4100, 3, []),
    ("Sunita Arora", "90000 00103", 2, 48, 1300, None, []),
    ("Rajiv Kapoor", "90000 00104", 7, 12, 6100, None, ["regular"]),
    ("Pooja Bansal", "90000 00105", 1, 75, 520, None, []),
    ("Manish Khanna", "90000 00106", 4, 33, 3000, 12, []),
    ("Deepa Nair", "90000 00107", 11, 4, 9800, None, ["regular", "vip"]),
    ("Karan Chopra", "90000 00108", 3, 58, 2200, None, []),
    ("Tanvi Joshi", "90000 00109", 6, 18, 4800, None, []),
    ("Arjun Bedi", "90000 00110", 2, 95, 900, None, []),
    ("Meera Saxena", "90000 00111", 8, 9, 6900, 20, ["regular"]),
    ("Gaurav Tandon", "90000 00112", 1, 120, 450, None, []),
]


def paise(rupees: int) -> int:
    return rupees * 100


class Seeder:
    def __init__(
        self,
        client: httpx.AsyncClient,
        headers: Headers,
        rng: random.Random,
        staff_password: str = DEMO_PASSWORD,
    ) -> None:
        self.client, self.h, self.rng = client, headers, rng
        self.staff_password = staff_password
        self.items: dict[str, Json] = {}
        self.ingredients: dict[str, Json] = {}
        self.tables: list[Json] = []
        self.report: dict[str, int] = {}

    async def call(
        self, method: str, path: str, ok: tuple[int, ...] = (200, 201, 204), **kw: Any
    ) -> Any:
        r = await self.client.request(method, f"{API}{path}", headers=self.h, **kw)
        if r.status_code not in ok:
            raise RuntimeError(f"{method} {path} failed with {r.status_code}: {r.text}")
        return r.json() if r.content else None

    def count(self, key: str, n: int = 1) -> None:
        self.report[key] = self.report.get(key, 0) + n

    # ---- catalog -------------------------------------------------------------------------------

    async def catalog(self) -> None:
        stations = {}
        for order, name in enumerate(STATIONS):
            stations[name] = (
                await self.call("POST", "/stations", json={"name": name, "sort_order": order})
            )["id"]
        spice = await self.call(
            "POST",
            "/modifier-groups",
            json={
                "name": "Spice level",
                "min_select": 0,
                "max_select": 1,
                "options": [{"name": n} for n in ("Mild", "Medium", "Hot")],
            },
        )
        extras = await self.call(
            "POST",
            "/modifier-groups",
            json={
                "name": "Extras",
                "min_select": 0,
                "max_select": 2,
                "options": [
                    {"name": "Extra butter", "price_delta": paise(15)},
                    {"name": "Add cheese", "price_delta": paise(30)},
                ],
            },
        )
        for sort, (category, (station, dishes)) in enumerate(MENU.items()):
            cat = await self.call(
                "POST", "/categories", json={"name": category, "sort_order": sort}
            )
            for n, (name, price, veg, extra) in enumerate(dishes):
                groups = ([spice["id"]] if extra.get("spice") else []) + (
                    [extras["id"]] if extra.get("extras") else []
                )
                variants = [
                    {"name": v, "price": paise(p), "is_default": i == len(extra["variants"]) - 1}
                    for i, (v, p) in enumerate(extra.get("variants", []))
                ]
                body: Json = {
                    "category_id": cat["id"],
                    "station_id": stations[station],
                    "name": name,
                    "description": extra.get("desc"),
                    "veg": veg,
                    "price": paise(price),
                    "tax_rate_bp": extra.get("tax", 500),
                    "prep_minutes": 8 if category in {"Breads", "Beverages", "Sides"} else 15,
                    "sort_order": n,
                    "variants": variants,
                    "modifier_group_ids": groups,
                }
                self.items[name] = await self.call("POST", "/menu/items", json=body)
                self.count("menu items")
        await self.combo(stations["Curry"])

    async def combo(self, station_id: str) -> None:
        cat = await self.call("POST", "/categories", json={"name": "Combos", "sort_order": 99})
        parts = [
            ("Paneer Butter Masala", 1),
            ("Dal Tadka", 1),
            ("Butter Naan", 2),
            ("Jeera Rice", 1),
            ("Gulab Jamun", 1),
        ]
        self.items["Veg Thali"] = await self.call(
            "POST",
            "/menu/items",
            json={
                "category_id": cat["id"],
                "station_id": station_id,
                "name": "Veg Thali",
                "description": "Paneer, dal, two naans, rice and a sweet",
                "kind": "combo",
                "price": paise(380),
                "components": [{"item_id": self.items[n]["id"], "quantity": q} for n, q in parts],
            },
        )
        self.count("menu items")

    # ---- stock ---------------------------------------------------------------------------------

    async def stock(self) -> None:
        lines = []
        for name, unit, qty, rupees, low in INGREDIENTS:
            ing = await self.call(
                "POST", "/ingredients", json={"name": name, "unit": unit, "low_threshold": low}
            )
            self.ingredients[name] = ing
            lines.append({"ingredient_id": ing["id"], "quantity": qty, "cost": paise(rupees)})
        await self.call(
            "POST",
            "/purchases",
            json={"invoice_no": "OPENING", "note": "Opening stock", "lines": lines},
        )
        self.count("ingredients", len(INGREDIENTS))
        for name, recipe in RECIPES.items():
            item = self.items[name]
            if isinstance(recipe, dict):
                ids = {v["name"]: v["id"] for v in item["variants"]}
                rows = [(ing, q, ids[v]) for v, lines_ in recipe.items() for ing, q in lines_]
            else:
                rows = [(ing, q, None) for ing, q in recipe]
            body = [
                {"ingredient_id": self.ingredients[ing]["id"], "quantity": q, "variant_id": vid}
                for ing, q, vid in rows
            ]
            await self.call("PUT", f"/menu/items/{item['id']}/recipe", json={"lines": body})
            self.count("recipes")

    # ---- floor and people ----------------------------------------------------------------------

    async def floor(self) -> None:
        number = 1
        for name, count, seats in SECTIONS:
            section = await self.call("POST", "/sections", json={"name": name})
            made = await self.call(
                "POST",
                "/tables/bulk",
                json={
                    "count": count,
                    "seats": seats,
                    "section_id": section["id"],
                    "start_number": number,
                },
            )
            self.tables += made
            number += count
        self.count("tables", len(self.tables))

    async def staff(self) -> None:
        for name, role, email, pin, pay, tips in STAFF:
            await self.call(
                "POST",
                "/staff",
                json={
                    "name": name,
                    "role": role,
                    "email": email,
                    "password": self.staff_password,
                    "pin": pin,
                    "profile": {
                        "base_pay": paise(pay),
                        "designation": role.title(),
                        "tip_eligible": tips,
                        "joined_on": "2025-04-01",
                    },
                },
            )
            self.count("staff")

    async def customers(self) -> None:
        today = utcnow().date()
        made: dict[str, Json] = {}
        for name, phone, *_ in CUSTOMERS:
            made[phone] = await self.call(
                "POST", "/customers", json={"phone": phone, "name": name, "whatsapp_opt_in": True}
            )
        async with get_sessionmaker()() as session:
            for _, phone, visits, ago, spend, birthday, tags in CUSTOMERS:
                last = utcnow() - timedelta(days=ago)
                values: Json = {
                    "visits": visits,
                    "lifetime_spend": paise(spend),
                    "last_visit_at": last,
                    "first_visit_at": last - timedelta(days=60 + visits * 12),
                    "tags": tags,
                }
                if birthday is not None:
                    day = today + timedelta(days=birthday)
                    values["birthday"] = date(1990, day.month, min(day.day, 28))
                await session.execute(
                    update(Customer).where(Customer.id == made[phone]["id"]).values(**values)
                )
            await session.commit()
        self.count("customers", len(CUSTOMERS))

    # ---- offers and trade ----------------------------------------------------------------------

    async def offers(self) -> None:
        await self.call(
            "POST",
            "/offers",
            json={
                "code": "WELCOME10",
                "kind": "percent",
                "value": 1000,
                "description": "10% off for first-timers",
                "min_bill": paise(500),
                "max_discount": paise(200),
            },
        )
        await self.call(
            "POST",
            "/journeys",
            json={
                "kind": "birthday",
                "message": "Happy birthday! Dinner for the birthday star is on us.",
                "offer_value": 1500,
                "valid_days": 14,
            },
        )
        await self.call(
            "POST",
            "/journeys",
            json={
                "kind": "winback",
                "message": "We miss you at Tadka House.",
                "offer_value": 1000,
                "valid_days": 14,
                "inactive_days": 45,
            },
        )
        self.count("offers", 3)

    def pick_order(self) -> list[Json]:
        names = [n for n, it in self.items.items() if it["kind"] == "dish"]
        dishes = self.rng.sample(names, self.rng.randint(2, 4))
        lines = []
        for name in dishes:
            item = self.items[name]
            line: Json = {"item_id": item["id"], "quantity": self.rng.randint(1, 3)}
            if item["variants"]:
                line["variant_id"] = self.rng.choice(item["variants"])["id"]
            lines.append(line)
        return lines

    async def trade(self, paid: int = 8, live: int = 3) -> None:
        regulars = [c for c in CUSTOMERS if c[3] <= 20]  # today's diners are the recent ones
        for index in range(paid + live):
            table = self.tables[index % len(self.tables)]
            order = await self.call(
                "POST", "/orders", json={"table_id": table["id"], "items": self.pick_order()}
            )
            self.count("orders")
            if index >= paid:
                continue
            bill = await self.call("POST", f"/sessions/{order['session_id']}/bill")
            customer = regulars[index % len(regulars)]
            await self.call(
                "PUT",
                f"/bills/{bill['id']}/customer",
                json={"phone": customer[1], "name": customer[0], "whatsapp_opt_in": True},
            )
            await self.call("POST", f"/bills/{bill['id']}/issue")
            total = (await self.call("GET", f"/bills/{bill['id']}"))["total"]
            method = self.rng.choice(["cash", "upi", "card"])
            await self.call(
                "POST", f"/bills/{bill['id']}/payments", json={"method": method, "amount": total}
            )
            self.count("paid bills")

    async def reservations(self) -> None:
        for hours, name, phone, guests in (
            (3, "Ritu Anand", "90000 00201", 4),
            (4, "Sameer Dutta", "90000 00202", 6),
        ):
            when = (utcnow() + timedelta(hours=hours)).isoformat()
            await self.call(
                "POST",
                "/reservations",
                json={"name": name, "phone": phone, "guests": guests, "starts_at": when},
            )
            self.count("reservations")


async def seed_demo(
    client: httpx.AsyncClient,
    headers: Headers,
    *,
    seed: int = 7,
    staff_password: str = DEMO_PASSWORD,
) -> dict[str, int]:
    """Fill an empty outlet. Raises if a menu already exists."""
    existing = await client.get(f"{API}/categories", headers=headers)
    if existing.status_code == 200 and existing.json():
        raise RuntimeError("This outlet already has a menu. Seed an empty outlet.")
    seeder = Seeder(client, headers, random.Random(seed), staff_password)
    await seeder.call(
        "PUT",
        "/settings/google_review_link",
        json={"value": "https://g.page/r/tadka-house-demo/review"},
    )
    await seeder.catalog()
    await seeder.stock()
    await seeder.floor()
    await seeder.staff()
    await seeder.customers()
    await seeder.offers()
    await seeder.reservations()
    await seeder.trade()
    return seeder.report
