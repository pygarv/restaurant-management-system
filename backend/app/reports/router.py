"""Reports API. Every report takes from and to (business days) and can be downloaded as CSV."""

from __future__ import annotations

import csv
import io
from datetime import date, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func, select

from app.billing.models import Bill
from app.campaigns.models import Campaign
from app.core.auth import require
from app.core.errors import NotFound
from app.core.models import Outlet
from app.core.principals import StaffPrincipal
from app.core.timeutil import business_date
from app.db import SessionDep
from app.inventory.models import Ingredient
from app.orders.models import GuestRequest, Order
from app.reports import queries

router = APIRouter(prefix="/reports", tags=["reports"])

Reader = Annotated[StaffPrincipal, Depends(require("reports.read"))]
Start = Annotated[date | None, Query(alias="from")]
End = Annotated[date | None, Query(alias="to")]
MONEY = {
    "sales",
    "food",
    "discount",
    "tax",
    "avg_bill",
    "revenue",
    "amount",
    "refunded",
    "net",
    "tips",
    "spend",
    "cost",
    "net_gain",
}
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
LIVE_ORDERS = ("placed", "accepted", "preparing", "ready")


def csv_response(name: str, rows: list[dict[str, Any]]) -> Response:
    out = io.StringIO()
    if rows:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({k: _cell(k, v) for k, v in row.items()})
    headers = {"Content-Disposition": f'attachment; filename="{name}.csv"'}
    return Response(out.getvalue(), media_type="text/csv", headers=headers)


def _cell(key: str, value: Any) -> Any:
    if key in MONEY and isinstance(value, int):
        return f"{value / 100:.2f}"
    if isinstance(value, str) and value.startswith(FORMULA_START):
        return "'" + value  # stops spreadsheets from running text as a formula
    return value


async def _outlet(session: SessionDep, p: StaffPrincipal) -> Outlet:
    outlet = await session.get(Outlet, p.outlet_id)
    if outlet is None:
        raise NotFound("Outlet not found")
    return outlet


def _respond(name: str, rows: list[dict[str, Any]], fmt: str) -> Response | list[dict[str, Any]]:
    return csv_response(name, rows) if fmt == "csv" else rows


Format = Annotated[str, Query(pattern="^(json|csv)$")]


@router.get("/sales", response_model=None)
async def sales(
    session: SessionDep,
    p: Reader,
    start: Start = None,
    end: End = None,
    group: Annotated[str, Query(pattern="^(day|hour|weekday)$")] = "day",
    format: Format = "json",
) -> Response | list[dict[str, Any]]:
    outlet = await _outlet(session, p)
    return _respond(
        f"sales-by-{group}",
        await queries.sales(session, outlet, queries.Window(outlet, start, end), group),
        format,
    )


@router.get("/items", response_model=None)
async def items(
    session: SessionDep, p: Reader, start: Start = None, end: End = None, format: Format = "json"
) -> Response | list[dict[str, Any]]:
    outlet = await _outlet(session, p)
    return _respond(
        "items", await queries.items(session, outlet, queries.Window(outlet, start, end)), format
    )


@router.get("/payments", response_model=None)
async def payments(
    session: SessionDep, p: Reader, start: Start = None, end: End = None, format: Format = "json"
) -> Response | list[dict[str, Any]]:
    outlet = await _outlet(session, p)
    return _respond(
        "payments",
        await queries.payments(session, outlet, queries.Window(outlet, start, end)),
        format,
    )


@router.get("/waiters", response_model=None)
async def waiters(
    session: SessionDep, p: Reader, start: Start = None, end: End = None, format: Format = "json"
) -> Response | list[dict[str, Any]]:
    outlet = await _outlet(session, p)
    return _respond(
        "waiters",
        await queries.waiters(session, outlet, queries.Window(outlet, start, end)),
        format,
    )


@router.get("/campaigns", response_model=None)
async def campaign_results(
    session: SessionDep, p: Reader, start: Start = None, end: End = None, format: Format = "json"
) -> Response | list[dict[str, Any]]:
    outlet = await _outlet(session, p)
    return _respond(
        "campaigns",
        await queries.campaign_roi(session, outlet, queries.Window(outlet, start, end)),
        format,
    )


@router.get("/customers")
async def customers(
    session: SessionDep, p: Reader, start: Start = None, end: End = None
) -> dict[str, Any]:
    outlet = await _outlet(session, p)
    return await queries.customers(session, outlet, queries.Window(outlet, start, end))


@router.get("/dashboard")
async def dashboard(session: SessionDep, p: Reader) -> dict[str, Any]:
    """Today at a glance, compared with the same weekday last week."""
    outlet = await _outlet(session, p)
    today = business_date(outlet.timezone)
    window = queries.Window(outlet, today, today)
    bills, total = await queries.day_total(session, outlet, today)
    last_bills, last_total = await queries.day_total(session, outlet, today - timedelta(days=7))

    async def count(q: Any) -> int:
        return int(await session.scalar(q) or 0)

    return {
        "day": today.isoformat(),
        "bills": bills,
        "sales": total,
        "avg_bill": total // bills if bills else 0,
        "last_week": {"bills": last_bills, "sales": last_total},
        "by_hour": await queries.sales(session, outlet, window, "hour"),
        "top_items": (await queries.items(session, outlet, window, limit=5)),
        "live_orders": await count(
            select(func.count())
            .select_from(Order)
            .where(Order.outlet_id == p.outlet_id, Order.status.in_(LIVE_ORDERS))
        ),
        "open_bills": await count(
            select(func.count())
            .select_from(Bill)
            .where(Bill.outlet_id == p.outlet_id, Bill.status.in_(("open", "issued")))
        ),
        "open_requests": await count(
            select(func.count())
            .select_from(GuestRequest)
            .where(GuestRequest.outlet_id == p.outlet_id, GuestRequest.status == "open")
        ),
        "low_stock": await count(
            select(func.count())
            .select_from(Ingredient)
            .where(
                Ingredient.outlet_id == p.outlet_id,
                Ingredient.active.is_(True),
                Ingredient.low_threshold > 0,
                Ingredient.stock <= Ingredient.low_threshold,
            )
        ),
        "campaigns_to_approve": await count(
            select(func.count())
            .select_from(Campaign)
            .where(Campaign.outlet_id == p.outlet_id, Campaign.status == "draft")
        ),
    }
