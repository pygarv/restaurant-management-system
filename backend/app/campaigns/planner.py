"""The AI planner. It sees only totals, never names or phone numbers. Whatever it proposes is
checked by the same rules a person's campaign goes through, and a person still approves it."""

from __future__ import annotations

import json
import re
import uuid
from datetime import timedelta
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy import extract, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.models import Bill
from app.campaigns import segments, service
from app.campaigns.llm import get_llm
from app.campaigns.models import Campaign
from app.core import flags
from app.core.errors import DomainError
from app.core.models import Outlet
from app.db import utcnow

MAX_PROPOSALS = 3
MAX_PERCENT = 30
MAX_AMOUNT_RUPEES = 500
DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]

SYSTEM = f"""You plan WhatsApp marketing for one restaurant. You get totals only, no personal data.
Reply with one JSON object: {{"campaigns": [...]}} with at most {MAX_PROPOSALS} entries.
Each entry has:
  "name": short title, at most 80 characters
  "goal": one sentence
  "rationale": why this will work, using the numbers you were given
  "template": one of "offer", "winback", "birthday_offer"
  "message": one plain line of at most 250 characters, friendly, no links, no phone numbers,
     no placeholders. Do not write the discount code; it is added for you.
  "segment": a list of up to 4 conditions {{"field", "op", "value"}} that must all hold.
     Number fields: {", ".join(segments.NUMERIC_FIELDS)} with ops {", ".join(segments.NUMERIC_OPS)}.
     Money fields are in paise. Tag field: "tag" with op "has" or "not_has" and a text value.
  "offer": {{"kind": "percent" or "amount", "value": number (percent up to {MAX_PERCENT}, or
     rupees up to {MAX_AMOUNT_RUPEES}), "min_bill_rupees": number, "valid_days": 1 to 30}}
Only use the conditions above. Only propose campaigns whose audience is above zero in the data.
Respect the weekly cap and budget you are given.
Return {{"campaigns": []}} if nothing is worth sending."""


class Proposal(BaseModel):
    name: str
    goal: str = ""
    rationale: str = ""
    template: str
    message: str
    segment: list[dict[str, Any]]
    offer: dict[str, Any] | None = None


async def build_context(session: AsyncSession, outlet: Outlet) -> dict[str, Any]:
    """Aggregates only."""

    async def size(*rules: tuple[str, str, int]) -> int:
        return await segments.count_audience(
            session, outlet.id, [{"field": f, "op": o, "value": v} for f, o, v in rules]
        )

    since = utcnow() - timedelta(days=56)
    dow = await session.execute(
        select(extract("dow", Bill.paid_at), func.count(), func.coalesce(func.sum(Bill.total), 0))
        .where(Bill.outlet_id == outlet.id, Bill.status == "paid", Bill.paid_at >= since)
        .group_by(extract("dow", Bill.paid_at))
    )
    weekdays = {
        DAYS[int(d)]: {"bills": n, "sales_rupees": int(total) // 100} for d, n, total in dow.all()
    }
    rails = await service.load_guardrails(session, outlet)
    return {
        "restaurant": outlet.name,
        "opted_in_customers": await size(),
        "lapsed_30_to_60_days": await size(
            ("days_since_last_visit", "gte", 30), ("days_since_last_visit", "lt", 60)
        ),
        "lapsed_60_days_or_more": await size(("days_since_last_visit", "gte", 60)),
        "new_in_last_30_days": await size(("days_since_first_visit", "lte", 30)),
        "birthdays_next_7_days": await size(("birthday_in_days", "lte", 7)),
        "regulars_3_plus_visits_in_90_days": await size(("visits_90d", "gte", 3)),
        "high_spenders_over_rs_5000_in_90_days": await size(("spend_90d", "gte", 500000)),
        "last_8_weeks_by_weekday": weekdays,
        "weekly_message_cap_per_customer": rails.weekly_cap,
        "budget_left_rupees": max(rails.budget - await service.month_spend(session, outlet.id), 0)
        // 100,
        "cost_per_message_rupees": rails.cost / 100,
    }


_LINK = re.compile(r"https?://|www\.", re.I)
_LONG_NUMBER = re.compile(r"\d[\d\s-]{8,}\d")


def vet(proposal: Proposal) -> dict[str, Any] | None:
    """Check a proposal against the house rules. Returns the offer spec to store, or raises."""
    service.check_content(proposal.template, proposal.message)
    if len(proposal.name) > 80 or not proposal.name.strip():
        raise DomainError("Name must be 1 to 80 characters")
    if _LINK.search(proposal.message) or _LONG_NUMBER.search(proposal.message):
        raise DomainError("The message must not contain links or phone numbers")
    if proposal.offer is None:
        return None
    kind, value = proposal.offer.get("kind"), proposal.offer.get("value")
    if not isinstance(value, int | float) or value <= 0:
        raise DomainError("Offer value must be a positive number")
    valid_days = int(proposal.offer.get("valid_days", 14))
    min_bill = int(float(proposal.offer.get("min_bill_rupees", 0)) * 100)
    if kind == "percent" and value <= MAX_PERCENT:
        spec = {"kind": "percent", "value": int(value * 100)}
    elif kind == "amount" and value <= MAX_AMOUNT_RUPEES:
        spec = {"kind": "amount", "value": int(value * 100)}
    else:
        raise DomainError("The offer is bigger than the house limit")
    spec |= {"min_bill": min_bill, "valid_days": valid_days}
    service.check_offer_spec(spec)
    return spec


async def plan(
    session: AsyncSession, outlet: Outlet, *, created_by: uuid.UUID | None
) -> tuple[list[Campaign], list[dict[str, str]]]:
    """Ask the model, validate, and save what passes as drafts. Returns (drafts, rejections)."""
    await flags.require_flag(session, outlet.id, "campaigns")
    context = await build_context(session, outlet)
    answer = await get_llm().complete_json(SYSTEM, json.dumps(context))
    drafts: list[Campaign] = []
    rejected: list[dict[str, str]] = []
    for raw in list(answer.get("campaigns", []))[:MAX_PROPOSALS]:
        label = str(raw.get("name", "?"))[:80] if isinstance(raw, dict) else "?"
        try:
            proposal = Proposal.model_validate(raw)
            spec = vet(proposal)
            if await segments.count_audience(session, outlet.id, proposal.segment) == 0:
                raise DomainError("Nobody matches this audience")
            drafts.append(
                await service.create_campaign(
                    session,
                    outlet.id,
                    name=proposal.name,
                    goal=proposal.goal[:200],
                    rationale=proposal.rationale,
                    source="ai",
                    template=proposal.template,
                    message=proposal.message,
                    rules=proposal.segment,
                    offer_spec=spec,
                    created_by=created_by,
                )
            )
        except (DomainError, ValidationError) as exc:
            rejected.append({"name": label, "reason": getattr(exc, "message", None) or str(exc)})
    return drafts, rejected
