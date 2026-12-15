"""Report queries. Ranges are whole business days, in the outlet's time zone."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any

from sqlalchemy import Date, Integer, case, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.models import Bill, Payment
from app.campaigns import service as campaigns
from app.campaigns.models import Campaign
from app.core.errors import Unprocessable
from app.core.models import Outlet, User
from app.core.phone import mask_phone
from app.core.security import decrypt
from app.core.timeutil import ROLLOVER, business_date, business_day_bounds
from app.customers.models import Customer
from app.orders.models import Order, OrderItem

MAX_DAYS = 366
WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
Row = dict[str, Any]


class Window:
    """An inclusive range of business days."""

    def __init__(self, outlet: Outlet, start: date | None, end: date | None) -> None:
        today = business_date(outlet.timezone)
        self.end_day = end or today
        self.start_day = start or self.end_day - timedelta(days=6)
        if self.start_day > self.end_day:
            raise Unprocessable("The start date is after the end date")
        if (self.end_day - self.start_day).days >= MAX_DAYS:
            raise Unprocessable(f"Pick a range of at most {MAX_DAYS} days")
        self.tz = outlet.timezone
        self.start = business_day_bounds(self.tz, self.start_day)[0]
        self.end = business_day_bounds(self.tz, self.end_day)[1]


def _shifted(column: Any, tz: str) -> Any:
    """Local time pulled back by the rollover, so 1 am counts toward the evening before."""
    return func.timezone(tz, column) - timedelta(hours=ROLLOVER.hour, minutes=ROLLOVER.minute)


def _paid_bills(outlet_id: uuid.UUID, w: Window) -> Any:
    return (
        (Bill.outlet_id == outlet_id)
        & (Bill.status == "paid")
        & (Bill.paid_at >= w.start)
        & (Bill.paid_at < w.end)
    )


async def sales(session: AsyncSession, outlet: Outlet, w: Window, group: str) -> list[Row]:
    shifted = _shifted(Bill.paid_at, w.tz)
    if group == "day":
        key: Any = cast(shifted, Date)
    elif group == "hour":
        key = cast(func.extract("hour", func.timezone(w.tz, Bill.paid_at)), Integer)
    elif group == "weekday":
        key = cast(func.extract("dow", shifted), Integer)
    else:
        raise Unprocessable("Group by day, hour or weekday")
    rows = await session.execute(
        select(
            key.label("k"),
            func.count(),
            func.coalesce(func.sum(Bill.total), 0),
            func.coalesce(func.sum(Bill.net), 0),
            func.coalesce(func.sum(Bill.discount), 0),
            func.coalesce(func.sum(Bill.cgst + Bill.sgst), 0),
        )
        .where(_paid_bills(outlet.id, w))
        .group_by("k")
        .order_by("k")
    )
    out: list[Row] = []
    for k, bills, total, net, discount, tax in rows.all():
        label = (
            WEEKDAYS[k]
            if group == "weekday"
            else (f"{k:02d}:00" if group == "hour" else k.isoformat())
        )
        out.append(
            {
                "key": label,
                "bills": bills,
                "sales": int(total),
                "food": int(net),
                "discount": int(discount),
                "tax": int(tax),
                "avg_bill": int(total) // bills,
            }
        )
    return out


async def items(session: AsyncSession, outlet: Outlet, w: Window, limit: int = 50) -> list[Row]:
    sold = case((OrderItem.status != "cancelled", OrderItem.quantity), else_=0)
    gone = case((OrderItem.status == "cancelled", OrderItem.quantity), else_=0)
    revenue = case((OrderItem.status != "cancelled", OrderItem.line_total), else_=0)
    rows = await session.execute(
        select(
            OrderItem.name,
            OrderItem.variant_name,
            func.sum(sold),
            func.sum(revenue),
            func.sum(gone),
        )
        .join(Order, Order.id == OrderItem.order_id)
        .where(Order.outlet_id == outlet.id, Order.created_at >= w.start, Order.created_at < w.end)
        .group_by(OrderItem.name, OrderItem.variant_name)
        .order_by(func.sum(revenue).desc(), OrderItem.name)
        .limit(limit)
    )
    return [
        {
            "item": f"{name} ({variant})" if variant else name,
            "quantity": int(q),
            "revenue": int(r),
            "cancelled": int(c),
        }
        for name, variant, q, r, c in rows.all()
    ]


async def payments(session: AsyncSession, outlet: Outlet, w: Window) -> list[Row]:
    rows = await session.execute(
        select(
            Payment.method,
            func.count(),
            func.sum(Payment.amount),
            func.sum(Payment.refunded),
            func.sum(Payment.tip),
        )
        .where(
            Payment.outlet_id == outlet.id,
            Payment.status == "success",
            Payment.completed_at >= w.start,
            Payment.completed_at < w.end,
        )
        .group_by(Payment.method)
        .order_by(func.sum(Payment.amount).desc())
    )
    return [
        {
            "method": m,
            "payments": n,
            "amount": int(a),
            "refunded": int(r),
            "net": int(a) - int(r),
            "tips": int(t),
        }
        for m, n, a, r, t in rows.all()
    ]


async def waiters(session: AsyncSession, outlet: Outlet, w: Window) -> list[Row]:
    live = OrderItem.status != "cancelled"
    rows = await session.execute(
        select(
            User.name,
            func.count(func.distinct(Order.id)),
            func.coalesce(func.sum(case((live, OrderItem.line_total), else_=0)), 0),
        )
        .select_from(Order)
        .join(OrderItem, OrderItem.order_id == Order.id)
        .outerjoin(User, User.id == Order.staff_id)
        .where(Order.outlet_id == outlet.id, Order.created_at >= w.start, Order.created_at < w.end)
        .group_by(User.name)
        .order_by(func.sum(case((live, OrderItem.line_total), else_=0)).desc())
    )
    return [
        {"waiter": name or "Guest QR orders", "orders": n, "sales": int(total)}
        for name, n, total in rows.all()
    ]


async def customers(session: AsyncSession, outlet: Outlet, w: Window) -> dict[str, Any]:
    base = Customer.outlet_id == outlet.id
    live = base & Customer.erased.is_(False) & Customer.merged_into.is_(None)

    async def count(*where: Any) -> int:
        return int(
            await session.scalar(select(func.count()).select_from(Customer).where(live, *where))
            or 0
        )

    spenders = await session.execute(
        select(Customer, func.count(), func.sum(Bill.total))
        .join(Bill, Bill.customer_id == Customer.id)
        .where(live, _paid_bills(outlet.id, w))
        .group_by(Customer.id)
        .order_by(func.sum(Bill.total).desc())
        .limit(10)
    )
    active = int(
        await session.scalar(
            select(func.count(func.distinct(Bill.customer_id))).where(
                _paid_bills(outlet.id, w), Bill.customer_id.is_not(None)
            )
        )
        or 0
    )
    returning = int(
        await session.scalar(
            select(func.count(func.distinct(Bill.customer_id)))
            .join(Customer, Customer.id == Bill.customer_id)
            .where(_paid_bills(outlet.id, w), Customer.first_visit_at < w.start)
        )
        or 0
    )
    return {
        "total": await count(),
        "opted_in": await count(Customer.whatsapp_opt_in.is_(True)),
        "new": await count(Customer.created_at >= w.start, Customer.created_at < w.end),
        "active": active,
        "returning": returning,
        "top": [
            {
                "name": c.name or "Guest",
                "phone": mask_phone(decrypt(c.phone_enc)),
                "visits": n,
                "spend": int(total),
            }
            for c, n, total in spenders.all()
        ],
    }


async def campaign_roi(session: AsyncSession, outlet: Outlet, w: Window) -> list[Row]:
    rows = await session.scalars(
        select(Campaign)
        .where(
            Campaign.outlet_id == outlet.id,
            Campaign.launched_at >= w.start,
            Campaign.launched_at < w.end,
        )
        .order_by(Campaign.launched_at.desc())
    )
    out: list[Row] = []
    for c in rows:
        st = await campaigns.stats(session, c)
        out.append(
            {
                "campaign": c.name,
                "source": c.source,
                "sent": st["sent"],
                "redeemed": st["redeemed"],
                "visits_after": st["visits_after"],
                "cost": st["cost"],
                "revenue": st["revenue"],
                "discount": st["discount"],
                "net_gain": st["revenue"] - st["discount"] - st["cost"],
            }
        )
    return out


async def day_total(session: AsyncSession, outlet: Outlet, day: date) -> tuple[int, int]:
    """(bills, sales) for one business day."""
    start, end = business_day_bounds(outlet.timezone, day)
    row = (
        await session.execute(
            select(func.count(), func.coalesce(func.sum(Bill.total), 0)).where(
                Bill.outlet_id == outlet.id,
                Bill.status == "paid",
                Bill.paid_at >= start,
                Bill.paid_at < end,
            )
        )
    ).one()
    return int(row[0]), int(row[1])
