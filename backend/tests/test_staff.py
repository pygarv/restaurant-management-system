import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import utcnow
from app.staff import payroll
from tests.test_orders import API, Headers, setup_floor

IST = timezone(timedelta(hours=5, minutes=30))


def pay_input(**kw: Any) -> payroll.PayInput:
    base: dict[str, Any] = {
        "employment": "monthly",
        "base_pay": 3_000_000,
        "ot_multiplier_pct": 150,
        "pf_bp": 0,
        "pt_flat": 0,
        "weekly_off": 6,
        "joined_on": None,
        "left_on": None,
        "month_first": date(2026, 11, 1),
        "today": date(2026, 12, 1),
        "standard_day_minutes": 480,
    }
    return payroll.PayInput(**{**base, **kw})


# ---- pay arithmetic ----------------------------------------------------------------------------


def test_monthly_pay_with_leave_absence_and_overtime() -> None:
    # November 2026 has 30 days and five Sundays (the weekly off).
    present = {date(2026, 11, d): 480 for d in (2, 3, 4, 5, 6, 7, 9, 10, 11, 12, 13, 14)}
    present |= {date(2026, 11, d): 480 for d in (16, 17, 18, 19, 20, 21, 23, 24, 25, 26)}
    present[date(2026, 11, 27)] = 600  # two hours over
    out = payroll.compute(
        pay_input(
            present=present,
            paid_leave={date(2026, 11, 28)},
            unpaid_leave={date(2026, 11, 30)},
        )
    )
    # 23 present + 1 paid leave + 5 Sundays = 29 payable; 1 unpaid leave; 0 absent
    assert out["present_days"] == 23 and out["weekly_off_days"] == 5
    assert out["payable_days"] == 29 and out["unpaid_leave_days"] == 1 and out["absent_days"] == 0
    assert out["base_pay"] == 2_900_000
    assert out["overtime_minutes"] == 120 and out["overtime_pay"] == 37_500  # 2 h at 1.5 x Rs 125/h


def test_hourly_pay() -> None:
    out = payroll.compute(
        pay_input(
            employment="hourly",
            base_pay=20_000,
            present={date(2026, 11, 2): 480, date(2026, 11, 3): 540},
        )
    )
    assert out["base_pay"] == 320_000 and out["overtime_pay"] == 30_000


def test_joining_mid_month_and_future_days() -> None:
    present = {date(2026, 11, d): 480 for d in range(16, 31) if d not in (22, 29)}
    out = payroll.compute(pay_input(joined_on=date(2026, 11, 16), present=present))
    assert out["payable_days"] == 15  # 16th to 30th, Sundays included
    live = payroll.compute(pay_input(today=date(2026, 11, 10), present={date(2026, 11, 2): 480}))
    assert live["absent_days"] == 7  # days 3 to 9 minus the Sunday on the 8th; 10th onward not over
    assert live["payable_days"] == 1 + 1 + 21  # present, the Sunday, and the 21 days still to come


def test_deductions() -> None:
    out = payroll.compute(
        pay_input(
            weekly_off=None,
            pf_bp=1200,
            pt_flat=20_000,
            present={date(2026, 11, 2): 480},
            today=date(2026, 11, 2),
        )
    )
    assert out["pf"] == round(out["base_pay"] * 0.12) and out["deductions"] == out["pf"] + 20_000
    assert out["gross"] == out["base_pay"]


# ---- accounts ----------------------------------------------------------------------------------


async def hire(
    client: httpx.AsyncClient, h: Headers, role: str = "waiter", **extra: Any
) -> dict[str, Any]:
    tag = uuid.uuid4().hex[:6]
    r = await client.post(
        f"{API}/staff",
        json={
            "name": f"{role} {tag}",
            "role": role,
            "email": f"{tag}@example.com",
            "password": "Passw0rd!",
            **extra,
        },
        headers=h,
    )
    assert r.status_code == 201, r.text
    out: dict[str, Any] = r.json()
    return out


async def sign_in(
    client: httpx.AsyncClient, person: dict[str, Any], password: str = "Passw0rd!"
) -> Headers:
    r = await client.post(
        f"{API}/auth/login", json={"identifier": person["email"], "password": password}
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def test_create_staff_with_profile_and_defaults(
    client: httpx.AsyncClient, owner: Headers
) -> None:
    w = await hire(
        client,
        owner,
        "waiter",
        profile={"base_pay": 1_800_000, "weekly_off": 2, "designation": "Captain"},
    )
    assert w["profile"]["tip_eligible"] is True and w["profile"]["base_pay"] == 1_800_000
    cook = await hire(client, owner, "kitchen")
    assert cook["profile"]["tip_eligible"] is False
    listed = (await client.get(f"{API}/staff", headers=owner)).json()
    assert {x["id"] for x in listed} >= {w["id"], cook["id"]}
    await sign_in(client, w)  # the new account works


async def test_staff_validation_and_owner_protection(
    client: httpx.AsyncClient, owner: Headers, make_user: Any, login: Any
) -> None:
    dup = await client.post(
        f"{API}/staff",
        json={"name": "X", "role": "waiter", "email": "again@example.com", "password": "Passw0rd!"},
        headers=owner,
    )
    assert dup.status_code == 201
    again = await client.post(
        f"{API}/staff",
        json={"name": "Y", "role": "waiter", "email": "AGAIN@example.com", "password": "Passw0rd!"},
        headers=owner,
    )
    assert again.status_code == 409
    assert (
        await client.post(f"{API}/staff", json={"name": "Z", "role": "waiter"}, headers=owner)
    ).status_code == 422
    unknown = await client.post(
        f"{API}/staff", json={"name": "Z", "role": "pirate", "pin": "1234"}, headers=owner
    )
    assert unknown.status_code == 422
    manager = await login(await make_user("manager"))
    deny = await client.post(
        f"{API}/staff",
        json={"name": "Boss", "role": "owner", "password": "Passw0rd!"},
        headers=manager,
    )
    assert deny.status_code == 403
    me = (await client.get(f"{API}/auth/me", headers=owner)).json()
    assert (
        await client.patch(f"{API}/staff/{me['user']['id']}", json={"active": False}, headers=owner)
    ).status_code == 409
    assert (
        await client.patch(
            f"{API}/staff/{me['user']['id']}", json={"role": "cashier"}, headers=owner
        )
    ).status_code == 409


async def test_deactivate_and_secret_reset_sign_people_out(
    client: httpx.AsyncClient, owner: Headers
) -> None:
    w = await hire(client, owner)
    first = await client.post(
        f"{API}/auth/login", json={"identifier": w["email"], "password": "Passw0rd!"}
    )
    refresh = first.json()["refresh_token"]
    r = await client.post(
        f"{API}/staff/{w['id']}/secret", json={"password": "NewPassw0rd!"}, headers=owner
    )
    assert r.status_code == 204
    assert (
        await client.post(f"{API}/auth/refresh", json={"refresh_token": refresh})
    ).status_code == 401
    assert (
        await client.post(
            f"{API}/auth/login", json={"identifier": w["email"], "password": "Passw0rd!"}
        )
    ).status_code == 401
    ok = await sign_in(client, w, "NewPassw0rd!")
    assert (await client.get(f"{API}/auth/me", headers=ok)).status_code == 200
    await client.patch(f"{API}/staff/{w['id']}", json={"active": False}, headers=owner)
    assert (
        await client.post(
            f"{API}/auth/login", json={"identifier": w["email"], "password": "NewPassw0rd!"}
        )
    ).status_code == 401
    pin = await client.post(f"{API}/staff/{w['id']}/secret", json={"pin": "12"}, headers=owner)
    assert pin.status_code == 422


async def test_waiter_cannot_manage_staff(client: httpx.AsyncClient, waiter: Headers) -> None:
    assert (await client.get(f"{API}/staff", headers=waiter)).status_code == 403


# ---- roster and attendance ---------------------------------------------------------------------


async def test_shifts_clash_and_copy_week(client: httpx.AsyncClient, owner: Headers) -> None:
    w = await hire(client, owner)
    start = datetime(2026, 12, 7, 9, tzinfo=IST)
    body = {
        "user_id": w["id"],
        "starts_at": start.isoformat(),
        "ends_at": (start + timedelta(hours=8)).isoformat(),
        "label": "Lunch",
    }
    ok = await client.post(f"{API}/shifts", json=body, headers=owner)
    assert ok.status_code == 201
    clash = await client.post(
        f"{API}/shifts",
        json={
            **body,
            "starts_at": (start + timedelta(hours=4)).isoformat(),
            "ends_at": (start + timedelta(hours=9)).isoformat(),
        },
        headers=owner,
    )
    assert clash.status_code == 409
    backwards = await client.post(
        f"{API}/shifts", json={**body, "ends_at": start.isoformat()}, headers=owner
    )
    assert backwards.status_code == 422
    copied = await client.post(
        f"{API}/shifts/copy-week",
        json={"from_start": "2026-12-07", "to_start": "2026-12-14"},
        headers=owner,
    )
    assert copied.json() == {"created": 1}
    again = await client.post(
        f"{API}/shifts/copy-week",
        json={"from_start": "2026-12-07", "to_start": "2026-12-14"},
        headers=owner,
    )
    assert again.json() == {"created": 0}  # already there, so skipped
    week = (
        await client.get(
            f"{API}/shifts", params={"start": "2026-12-07", "end": "2026-12-20"}, headers=owner
        )
    ).json()
    assert len(week) == 2 and week[0]["user_name"] == w["name"]


async def test_clock_in_out_and_lateness(client: httpx.AsyncClient, owner: Headers) -> None:
    w = await hire(client, owner)
    me = await sign_in(client, w)
    shift_start = utcnow() - timedelta(minutes=30)
    await client.post(
        f"{API}/shifts",
        json={
            "user_id": w["id"],
            "starts_at": shift_start.isoformat(),
            "ends_at": (shift_start + timedelta(hours=8)).isoformat(),
        },
        headers=owner,
    )
    assert (await client.post(f"{API}/attendance/clock-out", headers=me)).status_code == 409
    r = await client.post(f"{API}/attendance/clock-in", headers=me)
    assert r.status_code == 201 and r.json()["late_minutes"] == 20  # 30 minutes less 10 grace
    assert (await client.post(f"{API}/attendance/clock-in", headers=me)).status_code == 409
    here = (await client.get(f"{API}/attendance/now", headers=owner)).json()
    assert [x["user_id"] for x in here] == [w["id"]]
    out = await client.post(f"{API}/attendance/clock-out", headers=me)
    assert out.json()["minutes"] == 0 and out.json()["clock_out"] is not None
    today = date.today().isoformat()
    mine = await client.get(f"{API}/attendance", params={"start": today, "end": today}, headers=me)
    assert len(mine.json()) == 1
    other = await client.get(
        f"{API}/attendance",
        params={"start": today, "end": today, "user_id": str(uuid.uuid4())},
        headers=me,
    )
    assert other.status_code == 403
    assert (await client.get(f"{API}/staff", headers=me)).status_code == 403


async def test_manager_corrects_attendance(client: httpx.AsyncClient, owner: Headers) -> None:
    w = await hire(client, owner)
    start = datetime(2026, 11, 2, 9, tzinfo=IST)
    body = {
        "user_id": w["id"],
        "clock_in": start.isoformat(),
        "clock_out": (start + timedelta(hours=8)).isoformat(),
    }
    row = (await client.post(f"{API}/attendance", json=body, headers=owner)).json()
    assert row["minutes"] == 480 and row["source"] == "manager"
    overlap = await client.post(
        f"{API}/attendance",
        json={**body, "clock_in": (start + timedelta(hours=2)).isoformat()},
        headers=owner,
    )
    assert overlap.status_code == 409
    fixed = await client.patch(
        f"{API}/attendance/{row['id']}",
        json={"clock_out": (start + timedelta(hours=9)).isoformat()},
        headers=owner,
    )
    assert fixed.json()["minutes"] == 540
    bad = await client.patch(
        f"{API}/attendance/{row['id']}",
        json={"clock_out": (start - timedelta(hours=1)).isoformat()},
        headers=owner,
    )
    assert bad.status_code == 422


# ---- leave -------------------------------------------------------------------------------------


async def test_leave_flow(client: httpx.AsyncClient, owner: Headers) -> None:
    w = await hire(client, owner)
    me = await sign_in(client, w)
    first = (datetime.now().date() + timedelta(days=10)).isoformat()
    last = (datetime.now().date() + timedelta(days=12)).isoformat()
    r = await client.post(
        f"{API}/leave",
        json={"kind": "casual", "from_date": first, "to_date": last, "reason": "Family"},
        headers=me,
    )
    assert r.status_code == 201 and r.json()["days"] == 3 and r.json()["status"] == "pending"
    leave_id = r.json()["id"]
    overlap = await client.post(
        f"{API}/leave", json={"kind": "sick", "from_date": last, "to_date": last}, headers=me
    )
    assert overlap.status_code == 409
    too_long = await client.post(
        f"{API}/leave",
        json={
            "kind": "sick",
            "from_date": (datetime.now().date() + timedelta(days=30)).isoformat(),
            "to_date": (datetime.now().date() + timedelta(days=40)).isoformat(),
        },
        headers=me,
    )
    assert too_long.status_code == 422  # 11 days against a sick allowance of 6
    assert (
        await client.post(f"{API}/leave/{leave_id}/decide", json={"approve": True}, headers=me)
    ).status_code == 403
    pending = (await client.get(f"{API}/leave", params={"status": "pending"}, headers=owner)).json()
    assert [x["id"] for x in pending] == [leave_id]
    ok = await client.post(
        f"{API}/leave/{leave_id}/decide", json={"approve": True, "note": "Enjoy"}, headers=owner
    )
    assert ok.json()["status"] == "approved"
    assert (
        await client.post(f"{API}/leave/{leave_id}/decide", json={"approve": False}, headers=owner)
    ).status_code == 409
    bal = (await client.get(f"{API}/leave/balance", headers=me)).json()
    assert bal["taken"] == {"casual": 3} and bal["remaining"]["casual"] == 9
    cancelled = await client.post(f"{API}/leave/{leave_id}/cancel", headers=me)
    assert cancelled.json()["status"] == "cancelled"
    assert (await client.get(f"{API}/leave/balance", headers=me)).json()["taken"] == {}


# ---- tips, payroll, performance ----------------------------------------------------------------


async def paid_visit(
    client: httpx.AsyncClient, owner: Headers, waiter_headers: Headers, tip: int
) -> dict[str, Any]:
    st = await setup_floor(client, owner)
    placed = await client.post(
        f"{API}/orders",
        json={"table_id": st.table["id"], "items": [{"item_id": st.naan["id"], "quantity": 2}]},
        headers=waiter_headers,
    )
    assert placed.status_code == 201, placed.text
    sid = placed.json()["session_id"]
    bill = (await client.post(f"{API}/sessions/{sid}/bill", headers=owner)).json()
    await client.post(f"{API}/bills/{bill['id']}/issue", headers=owner)
    r = await client.post(
        f"{API}/bills/{bill['id']}/payments",
        json={"method": "cash", "amount": bill["total"], "tip": tip},
        headers=owner,
    )
    assert r.json()["status"] == "paid"
    out: dict[str, Any] = r.json()
    return out


async def test_tip_goes_to_the_tables_waiter(client: httpx.AsyncClient, owner: Headers) -> None:
    w = await hire(client, owner, "waiter")
    other = await hire(client, owner, "waiter")
    me = await sign_in(client, w)
    bill = await paid_visit(client, owner, me, tip=5000)
    day = date.today().isoformat()
    mine = (
        await client.get(
            f"{API}/me/tips", params={"start": "2000-01-01", "end": "2100-01-01"}, headers=me
        )
    ).json()
    assert mine == {"tips": 5000}
    theirs = (
        await client.get(
            f"{API}/me/tips",
            params={"start": "2000-01-01", "end": "2100-01-01"},
            headers=await sign_in(client, other),
        )
    ).json()
    assert theirs == {"tips": 0}
    # voiding the bill takes the unpaid tip share back
    pid = bill["payments"][0]["id"]
    await client.post(
        f"{API}/bills/{bill['id']}/payments/{pid}/refund",
        json={"amount": bill["total"], "reason": "x"},
        headers=owner,
    )
    await client.post(f"{API}/bills/{bill['id']}/void", json={"reason": "x"}, headers=owner)
    assert (
        await client.get(
            f"{API}/me/tips", params={"start": "2000-01-01", "end": "2100-01-01"}, headers=me
        )
    ).json() == {"tips": 0}
    _ = day


async def test_tip_pool_splits_between_staff_on_duty(
    client: httpx.AsyncClient, owner: Headers
) -> None:
    await client.put(f"{API}/settings/staff.tip_mode", json={"value": "pool"}, headers=owner)
    a, b, off = await hire(client, owner), await hire(client, owner), await hire(client, owner)
    for person in (a, b):
        await client.post(f"{API}/attendance/clock-in", headers=await sign_in(client, person))
    bill = await paid_visit(client, owner, owner, tip=5001)
    assert bill["tips"] == 5001
    totals = []
    for person in (a, b, off):
        h = await sign_in(client, person)
        totals.append(
            (
                await client.get(
                    f"{API}/me/tips", params={"start": "2000-01-01", "end": "2100-01-01"}, headers=h
                )
            ).json()["tips"]
        )
    assert sorted(totals) == [0, 2500, 2501]


async def test_payroll_run_adjust_finalize_and_payslip(
    client: httpx.AsyncClient, owner: Headers, make_user: Any, login: Any
) -> None:
    w = await hire(
        client, owner, profile={"base_pay": 3_000_000, "pf_bp": 1200, "designation": "Captain"}
    )
    today = datetime.now().date()
    prev_last = today.replace(day=1) - timedelta(days=1)
    month = prev_last.strftime("%Y-%m")
    for day in (1, 2, 3):
        start = datetime(prev_last.year, prev_last.month, day, 9, tzinfo=IST)
        r = await client.post(
            f"{API}/attendance",
            json={
                "user_id": w["id"],
                "clock_in": start.isoformat(),
                "clock_out": (start + timedelta(hours=8)).isoformat(),
            },
            headers=owner,
        )
        assert r.status_code == 201, r.text
    manager = await login(await make_user("manager"))
    assert (
        await client.post(f"{API}/payroll/runs", json={"month": month}, headers=manager)
    ).status_code == 403
    assert (
        await client.post(f"{API}/payroll/runs", json={"month": "2026-13"}, headers=owner)
    ).status_code == 422
    run = (await client.post(f"{API}/payroll/runs", json={"month": month}, headers=owner)).json()
    slip = next(x for x in run["payslips"] if x["user_id"] == w["id"])
    days = prev_last.day
    assert slip["figures"]["present_days"] == 3 and slip["figures"]["absent_days"] == days - 3
    assert slip["figures"]["base_pay"] == round(3_000_000 * 3 / days)
    assert slip["net"] == slip["gross"] - slip["figures"]["pf"]
    assert (await client.get(f"{API}/payroll/runs/{run['id']}", headers=manager)).status_code == 200
    adj = await client.post(
        f"{API}/payroll/runs/{run['id']}/adjustments",
        json={"user_id": w["id"], "label": "Advance", "amount": -10000},
        headers=owner,
    )
    assert (
        next(x for x in adj.json()["payslips"] if x["user_id"] == w["id"])["net"]
        == slip["net"] - 10000
    )
    rebuilt = (
        await client.post(f"{API}/payroll/runs", json={"month": month}, headers=owner)
    ).json()
    assert (
        next(x for x in rebuilt["payslips"] if x["user_id"] == w["id"])["net"]
        == slip["net"] - 10000
    )
    mine = await sign_in(client, w)
    assert (
        await client.get(f"{API}/payroll/runs/{run['id']}/payslips/{w['id']}.pdf", headers=mine)
    ).status_code == 409
    fin = await client.post(f"{API}/payroll/runs/{run['id']}/finalize", headers=owner)
    assert fin.json()["status"] == "finalized"
    assert (
        await client.post(f"{API}/payroll/runs", json={"month": month}, headers=owner)
    ).status_code == 409
    assert (
        await client.post(f"{API}/payroll/runs/{run['id']}/finalize", headers=owner)
    ).status_code == 409
    pdf = await client.get(f"{API}/payroll/runs/{run['id']}/payslips/{w['id']}.pdf", headers=mine)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    someone = await hire(client, owner)
    denied = await client.get(
        f"{API}/payroll/runs/{run['id']}/payslips/{w['id']}.pdf",
        headers=await sign_in(client, someone),
    )
    assert denied.status_code == 403
    assert (await client.get(f"{API}/payroll/runs", headers=owner)).json()[0][
        "status"
    ] == "finalized"


async def test_performance_report(
    client: httpx.AsyncClient, owner: Headers, db: AsyncSession
) -> None:
    w = await hire(client, owner, "waiter")
    me = await sign_in(client, w)
    await client.post(f"{API}/attendance/clock-in", headers=me)
    await paid_visit(client, owner, me, tip=3000)
    sid = (await client.get(f"{API}/orders", headers=owner)).json()[0]["session_id"]
    assert sid
    today = date.today().isoformat()
    rows = (
        await client.get(
            f"{API}/staff-performance", params={"start": today, "end": today}, headers=owner
        )
    ).json()
    mine = next(r for r in rows if r["user_id"] == w["id"])
    assert mine["visits"] == 1 and mine["sales"] == 12600 and mine["average_bill"] == 12600
    assert mine["tips"] == 3000 and mine["rating"] is None
    bad = await client.get(
        f"{API}/staff-performance",
        params={"start": "2026-12-02", "end": "2026-12-01"},
        headers=owner,
    )
    assert bad.status_code == 422
