"""Segment rules: a short list of conditions, all of which must hold. Compiled to SQL."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel
from sqlalchemy import ColumnElement, Float, Select, cast, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.models import Bill
from app.campaigns.models import CustomerFeatures
from app.core.errors import Unprocessable
from app.customers.models import Customer
from app.db import utcnow

NUMERIC_OPS = ("eq", "ne", "gt", "gte", "lt", "lte")
# Fields a rule may use. Money fields are paise.
NUMERIC_FIELDS = (
    "visits",
    "lifetime_spend",
    "points",
    "wallet",
    "days_since_last_visit",
    "days_since_first_visit",
    "visits_90d",
    "spend_90d",
    "avg_bill",
    "birthday_in_days",
    "anniversary_in_days",
)
TAG_OPS = ("has", "not_has")


class Rule(BaseModel):
    field: str
    op: str
    value: int | str


def check_rules(raw: list[dict[str, Any]]) -> list[Rule]:
    """Parse and validate. Raises Unprocessable with a message a person can act on."""
    if len(raw) > 6:
        raise Unprocessable("Use at most 6 conditions")
    rules: list[Rule] = []
    for item in raw:
        rule = Rule.model_validate(item)
        if rule.field == "tag":
            if rule.op not in TAG_OPS or not isinstance(rule.value, str) or not rule.value:
                raise Unprocessable("A tag rule needs op has or not_has and a tag name")
        elif rule.field in NUMERIC_FIELDS:
            if rule.op not in NUMERIC_OPS or not isinstance(rule.value, int):
                raise Unprocessable(
                    f"{rule.field} needs a number and one of {', '.join(NUMERIC_OPS)}"
                )
        else:
            raise Unprocessable(f"Unknown field {rule.field}")
        rules.append(rule)
    return rules


def _days_until(column: Any, today: datetime) -> ColumnElement[Any]:
    """Days until the next occurrence of a yearly date (leap days are ignored)."""
    doy = func.extract("doy", column)
    return func.mod(doy - today.timetuple().tm_yday + 365, 365)


def _days_since(column: Any, now: datetime) -> ColumnElement[Any]:
    return cast(func.extract("epoch", now - column) / 86400, Float)


def _expression(field: str, now: datetime) -> ColumnElement[Any]:
    match field:
        case "days_since_last_visit":
            return _days_since(Customer.last_visit_at, now)
        case "days_since_first_visit":
            return _days_since(Customer.first_visit_at, now)
        case "birthday_in_days":
            return _days_until(Customer.birthday, now)
        case "anniversary_in_days":
            return _days_until(Customer.anniversary, now)
        case "visits_90d" | "spend_90d" | "avg_bill":
            return func.coalesce(getattr(CustomerFeatures, field), 0)
        case _:
            return getattr(Customer, field)  # type: ignore[no-any-return]


def _clause(rule: Rule, now: datetime) -> ColumnElement[bool]:
    if rule.field == "tag":
        has = Customer.tags.contains([rule.value])
        return has if rule.op == "has" else ~has
    column, value = _expression(rule.field, now), rule.value
    return {
        "eq": column == value,
        "ne": column != value,
        "gt": column > value,
        "gte": column >= value,
        "lt": column < value,
        "lte": column <= value,
    }[rule.op]


def audience_query(
    outlet_id: uuid.UUID, rules: list[Rule], *, now: datetime | None = None
) -> Select[Customer]:
    """Opted-in, live customers who match every rule."""
    now = now or utcnow()
    q = (
        select(Customer)
        .outerjoin(CustomerFeatures, CustomerFeatures.customer_id == Customer.id)
        .where(
            Customer.outlet_id == outlet_id,
            Customer.whatsapp_opt_in.is_(True),
            Customer.erased.is_(False),
            Customer.merged_into.is_(None),
        )
    )
    for rule in rules:
        q = q.where(_clause(rule, now))
    return q


async def count_audience(
    session: AsyncSession, outlet_id: uuid.UUID, raw: list[dict[str, Any]]
) -> int:
    sub = audience_query(outlet_id, check_rules(raw)).subquery()
    return int(await session.scalar(select(func.count()).select_from(sub)) or 0)


async def audience(
    session: AsyncSession, outlet_id: uuid.UUID, raw: list[dict[str, Any]]
) -> list[Customer]:
    q = audience_query(outlet_id, check_rules(raw)).order_by(Customer.created_at)
    return list(await session.scalars(q))


async def compute_features(session: AsyncSession, outlet_id: uuid.UUID) -> int:
    """Rebuild the 90 day figures from paid bills."""
    since = datetime.now(UTC) - timedelta(days=90)
    rows = (
        await session.execute(
            select(Bill.customer_id, func.count(), func.sum(Bill.total))
            .where(
                Bill.outlet_id == outlet_id,
                Bill.status == "paid",
                Bill.customer_id.is_not(None),
                Bill.paid_at >= since,
            )
            .group_by(Bill.customer_id)
        )
    ).all()
    now = utcnow()
    live: set[uuid.UUID] = set()
    for customer_id, visits, spend in rows:
        assert customer_id is not None
        live.add(customer_id)
        values = {
            "customer_id": customer_id,
            "outlet_id": outlet_id,
            "visits_90d": visits,
            "spend_90d": int(spend),
            "avg_bill": int(spend) // visits,
            "computed_at": now,
        }
        stmt = insert(CustomerFeatures).values(values)
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=["customer_id"],
                set_={k: v for k, v in values.items() if k != "customer_id"},
            )
        )
    # Customers with no bill in the window drop back to zero.
    stale = (
        select(CustomerFeatures)
        .where(CustomerFeatures.outlet_id == outlet_id)
        .where(CustomerFeatures.customer_id.not_in(live) if live else True)  # type: ignore[arg-type]
    )
    for row in await session.scalars(stale):
        row.visits_90d, row.spend_90d, row.avg_bill, row.computed_at = 0, 0, 0, now
    await session.flush()
    return len(rows)
