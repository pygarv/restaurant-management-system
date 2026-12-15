"""Campaigns and journeys: guardrails, launching, and results."""

from __future__ import annotations

import secrets
import uuid
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.models import Bill
from app.campaigns import offers, segments
from app.campaigns.models import Campaign, Journey, JourneyRun, Offer, OfferRedemption
from app.core import flags
from app.core.errors import Conflict, NotFound, Unprocessable
from app.core.models import Outlet
from app.customers.models import Customer
from app.db import utcnow
from app.messaging import service as messaging
from app.messaging.models import OutboundMessage
from app.messaging.templates import get_template

MARKETING_TEMPLATES = ("offer", "winback", "birthday_offer")
SENT_STATES = ("queued", "sending", "sent", "delivered", "read")
JOURNEYS = {
    "birthday": ("birthday_offer", "BDAY", "birthday_in_days"),
    "anniversary": ("offer", "ANNIV", "anniversary_in_days"),
    "winback": ("winback", "BACK", "days_since_last_visit"),
}


# ---- guardrails --------------------------------------------------------------------------------


class Guardrails:
    """The limits for one outlet, read once per run."""

    def __init__(
        self, outlet: Outlet, weekly_cap: int, quiet: tuple[int, int], budget: int, cost: int
    ) -> None:
        self.outlet = outlet
        self.weekly_cap = weekly_cap
        self.quiet_start, self.quiet_end = quiet
        self.budget = budget
        self.cost = cost

    def send_time(self, now: datetime) -> datetime:
        """Move a send out of quiet hours to the first allowed moment."""
        zone = ZoneInfo(self.outlet.timezone)
        local = now.astimezone(zone)
        hour, start, end = local.hour, self.quiet_start, self.quiet_end
        wraps = start > end
        quiet = (hour >= start or hour < end) if wraps else (start <= hour < end)
        if not quiet:
            return now
        day = local.date() + timedelta(days=1) if (wraps and hour >= start) else local.date()
        return (
            datetime.combine(day, datetime.min.time(), tzinfo=zone)
            .replace(hour=end)
            .astimezone(now.tzinfo)
        )


async def load_guardrails(session: AsyncSession, outlet: Outlet) -> Guardrails:
    async def setting(key: str) -> int:
        return int(await flags.get_setting(session, outlet.id, key))

    return Guardrails(
        outlet,
        await setting("campaigns.weekly_cap"),
        (await setting("campaigns.quiet_start_hour"), await setting("campaigns.quiet_end_hour")),
        await setting("campaigns.monthly_budget_paise"),
        await setting("campaigns.cost_per_message_paise"),
    )


async def month_spend(session: AsyncSession, outlet_id: uuid.UUID) -> int:
    start = utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    total = await session.scalar(
        select(func.coalesce(func.sum(OutboundMessage.cost), 0)).where(
            OutboundMessage.outlet_id == outlet_id,
            OutboundMessage.category == "marketing",
            OutboundMessage.status.in_(SENT_STATES),
            OutboundMessage.created_at >= start,
        )
    )
    return int(total or 0)


async def _recent_counts(session: AsyncSession, outlet_id: uuid.UUID) -> dict[uuid.UUID, int]:
    rows = await session.execute(
        select(OutboundMessage.customer_id, func.count())
        .where(
            OutboundMessage.outlet_id == outlet_id,
            OutboundMessage.category == "marketing",
            OutboundMessage.status.in_(SENT_STATES),
            OutboundMessage.created_at >= utcnow() - timedelta(days=7),
            OutboundMessage.customer_id.is_not(None),
        )
        .group_by(OutboundMessage.customer_id)
    )
    return {cid: n for cid, n in rows.all() if cid}


async def require_running(session: AsyncSession, outlet_id: uuid.UUID) -> None:
    await flags.require_flag(session, outlet_id, "campaigns")
    if await flags.get_setting(session, outlet_id, "campaigns.paused"):
        raise Conflict("Campaigns are paused for this outlet", code="campaigns_paused")


async def send_to(
    session: AsyncSession,
    outlet: Outlet,
    customers: list[Customer],
    *,
    template: str,
    values_for: Any,
    campaign_id: uuid.UUID | None,
    rails: Guardrails,
) -> tuple[int, int]:
    """Queue one message per customer, honouring the weekly cap, quiet hours and the budget.
    Returns (queued, skipped)."""
    recent = await _recent_counts(session, outlet.id)
    room = rails.budget - await month_spend(session, outlet.id)
    when = rails.send_time(utcnow())
    queued = skipped = 0
    for customer in customers:
        reason = None
        if recent.get(customer.id, 0) >= rails.weekly_cap:
            reason = "weekly_cap"
        elif room < rails.cost:
            reason = "budget"
        row = await messaging.enqueue(
            session,
            outlet.id,
            messaging.customer_phone(customer),
            template,
            values_for(customer),
            customer=customer,
            campaign_id=campaign_id,
            when=when,
            skip_reason=reason,
        )
        if row.status == "skipped":
            skipped += 1
            continue
        queued += 1
        room -= rails.cost
    return queued, skipped


# ---- campaigns ---------------------------------------------------------------------------------


def check_content(template: str, message: str) -> None:
    if template not in MARKETING_TEMPLATES:
        raise Unprocessable(f"Template must be one of {', '.join(MARKETING_TEMPLATES)}")
    if not message.strip() or len(message) > 300:
        raise Unprocessable("The message must be 1 to 300 characters")
    if "{{" in message or "\n" in message:
        raise Unprocessable("The message must be one plain line")


def check_offer_spec(spec: dict[str, Any] | None) -> None:
    if spec is None:
        return
    if spec.get("kind") not in ("percent", "amount") or not isinstance(spec.get("value"), int):
        raise Unprocessable("The offer needs a kind (percent or amount) and a whole-number value")
    if spec["value"] <= 0 or (spec["kind"] == "percent" and spec["value"] > 10000):
        raise Unprocessable("The offer value is out of range")
    if not 1 <= int(spec.get("valid_days", 14)) <= 60:
        raise Unprocessable("An offer must be valid for 1 to 60 days")


async def create_campaign(
    session: AsyncSession,
    outlet_id: uuid.UUID,
    *,
    name: str,
    message: str,
    template: str = "offer",
    goal: str = "",
    rationale: str = "",
    source: str = "manual",
    rules: list[dict[str, Any]],
    offer_spec: dict[str, Any] | None = None,
    offer_id: uuid.UUID | None = None,
    send_at: datetime | None = None,
    created_by: uuid.UUID | None = None,
) -> Campaign:
    check_content(template, message)
    check_offer_spec(offer_spec)
    size = await segments.count_audience(session, outlet_id, rules)
    if offer_id and not await session.scalar(
        select(Offer.id).where(Offer.id == offer_id, Offer.outlet_id == outlet_id)
    ):
        raise NotFound("Offer not found")
    row = Campaign(
        outlet_id=outlet_id,
        name=name,
        goal=goal,
        rationale=rationale,
        source=source,
        template=template,
        message=message,
        rules=[r.model_dump() for r in segments.check_rules(rules)],
        offer_spec=offer_spec,
        offer_id=offer_id,
        send_at=send_at,
        audience_size=size,
        created_by=created_by,
    )
    session.add(row)
    await session.flush()
    return row


async def get_campaign(
    session: AsyncSession, outlet_id: uuid.UUID, campaign_id: uuid.UUID
) -> Campaign:
    row = await session.get(Campaign, campaign_id, with_for_update=True)
    if row is None or row.outlet_id != outlet_id:
        raise NotFound("Campaign not found")
    return row


async def approve(session: AsyncSession, campaign: Campaign, user_id: uuid.UUID) -> Campaign:
    if campaign.status != "draft":
        raise Conflict("Only a draft can be approved")
    await require_running(session, campaign.outlet_id)
    campaign.status, campaign.approved_by, campaign.approved_at = "approved", user_id, utcnow()
    if campaign.send_at is None or campaign.send_at <= utcnow():
        await launch(session, campaign)
    return campaign


def reject(campaign: Campaign) -> None:
    if campaign.status not in ("draft", "approved"):
        raise Conflict("This campaign can no longer be stopped")
    campaign.status = "rejected" if campaign.status == "draft" else "cancelled"


async def _offer_for(session: AsyncSession, campaign: Campaign) -> Offer | None:
    if campaign.offer_id:
        return await session.get(Offer, campaign.offer_id)
    spec = campaign.offer_spec
    if not spec:
        return None
    today = utcnow().date()
    offer = await offers.create_offer(
        session,
        campaign.outlet_id,
        code=f"C{secrets.token_hex(3).upper()}",
        kind=spec["kind"],
        value=int(spec["value"]),
        description=campaign.name,
        min_bill=int(spec.get("min_bill", 0)),
        max_discount=spec.get("max_discount"),
        valid_from=today,
        valid_till=today + timedelta(days=int(spec.get("valid_days", 14))),
    )
    campaign.offer_id = offer.id
    return offer


def _till(offer: Offer | None) -> str:
    return f"{offer.valid_till:%d %b}" if offer and offer.valid_till else "soon"


def offer_values(
    outlet: Outlet, customer: Customer, message: str, offer: Offer | None
) -> dict[str, str]:
    return {
        "name": customer.name or "there",
        "restaurant": outlet.name,
        "message": message,
        "code": offer.code if offer else "no code needed",
        "valid_till": _till(offer),
    }


async def launch(session: AsyncSession, campaign: Campaign) -> Campaign:
    """Queue the messages. Runs once, when an approved campaign comes due."""
    if campaign.status != "approved":
        raise Conflict("Only an approved campaign can be sent")
    await require_running(session, campaign.outlet_id)
    outlet = await session.get(Outlet, campaign.outlet_id)
    assert outlet is not None
    rails = await load_guardrails(session, outlet)
    people = await segments.audience(session, outlet.id, campaign.rules)
    need = len(people) * rails.cost
    if need > rails.budget - await month_spend(session, outlet.id):
        raise Conflict("This would go over the monthly messaging budget", code="over_budget")
    offer = await _offer_for(session, campaign)
    get_template(campaign.template)
    campaign.queued, campaign.skipped = await send_to(
        session,
        outlet,
        people,
        template=campaign.template,
        values_for=lambda c: (
            offer_values(outlet, c, campaign.message, offer)
            | ({"code": offer.code} if offer else {})
        ),
        campaign_id=campaign.id,
        rails=rails,
    )
    campaign.audience_size = len(people)
    campaign.status, campaign.launched_at = "sent", utcnow()
    return campaign


async def launch_due(session: AsyncSession, outlet_id: uuid.UUID) -> int:
    due = await session.scalars(
        select(Campaign)
        .where(
            Campaign.outlet_id == outlet_id,
            Campaign.status == "approved",
            Campaign.send_at <= utcnow(),
        )
        .with_for_update(skip_locked=True)
    )
    count = 0
    for campaign in due:
        try:
            await launch(session, campaign)
            count += 1
        except Conflict:
            continue  # paused or over budget: stays approved and is retried
    return count


# ---- results -----------------------------------------------------------------------------------


async def stats(session: AsyncSession, campaign: Campaign) -> dict[str, int]:
    """Delivery, redemptions, and revenue from the offer plus visits within a week of the send."""
    rows = await session.execute(
        select(
            OutboundMessage.status, func.count(), func.coalesce(func.sum(OutboundMessage.cost), 0)
        )
        .where(OutboundMessage.campaign_id == campaign.id)
        .group_by(OutboundMessage.status)
    )
    by_status = {status: (n, cost) for status, n, cost in rows.all()}
    redeemed = revenue = discount = 0
    if campaign.offer_id:
        row = (
            await session.execute(
                select(
                    func.count(),
                    func.coalesce(func.sum(Bill.total), 0),
                    func.coalesce(func.sum(OfferRedemption.amount), 0),
                )
                .select_from(OfferRedemption)
                .join(Bill, Bill.id == OfferRedemption.bill_id)
                .where(
                    OfferRedemption.offer_id == campaign.offer_id,
                    OfferRedemption.paid_at.is_not(None),
                )
            )
        ).one()
        redeemed, revenue, discount = int(row[0]), int(row[1]), int(row[2])
    visits = await _visits_after(session, campaign)
    return {
        "audience": campaign.audience_size,
        "queued": campaign.queued,
        "skipped": campaign.skipped,
        "sent": sum(n for st, (n, _) in by_status.items() if st in ("sent", "delivered", "read")),
        "delivered": sum(n for st, (n, _) in by_status.items() if st in ("delivered", "read")),
        "read": by_status.get("read", (0, 0))[0],
        "failed": by_status.get("failed", (0, 0))[0],
        "cost": sum(c for st, (_, c) in by_status.items() if st in SENT_STATES),
        "redeemed": redeemed,
        "revenue": revenue,
        "discount": discount,
        "visits_after": visits,
    }


async def _visits_after(session: AsyncSession, campaign: Campaign) -> int:
    if campaign.launched_at is None:
        return 0
    recipients = select(OutboundMessage.customer_id).where(
        OutboundMessage.campaign_id == campaign.id, OutboundMessage.status.in_(SENT_STATES)
    )
    return int(
        await session.scalar(
            select(func.count()).where(
                Bill.outlet_id == campaign.outlet_id,
                Bill.status == "paid",
                Bill.customer_id.in_(recipients),
                Bill.paid_at >= campaign.launched_at,
                Bill.paid_at < campaign.launched_at + timedelta(days=7),
            )
        )
        or 0
    )


# ---- journeys ----------------------------------------------------------------------------------


async def create_journey(session: AsyncSession, outlet_id: uuid.UUID, **data: Any) -> Journey:
    kind = data["kind"]
    if kind not in JOURNEYS:
        raise Unprocessable(f"Journey kind must be one of {', '.join(JOURNEYS)}")
    check_content(JOURNEYS[kind][0], data["message"])
    check_offer_spec(
        {"kind": data["offer_kind"], "value": data["offer_value"], "valid_days": data["valid_days"]}
    )
    dup = await session.scalar(
        select(Journey.id).where(Journey.outlet_id == outlet_id, Journey.kind == kind)
    )
    if dup:
        raise Conflict(f"A {kind} journey already exists", code="journey_exists")
    row = Journey(outlet_id=outlet_id, **data)
    session.add(row)
    await session.flush()
    return row


def _period(kind: str, customer: Customer, today: date) -> str:
    # Birthdays and anniversaries repeat yearly; a win-back is keyed to the visit it follows.
    if kind == "winback":
        return f"visit-{customer.last_visit_at:%Y%m%d}" if customer.last_visit_at else "never"
    return str(today.year)


def _journey_rules(journey: Journey) -> list[dict[str, Any]]:
    _, _, field = JOURNEYS[journey.kind]
    if journey.kind == "winback":
        return [{"field": field, "op": "gte", "value": journey.inactive_days}]
    return [{"field": field, "op": "eq", "value": 0}]


async def run_journeys(session: AsyncSession, outlet: Outlet) -> int:
    """Send today's birthday, anniversary and win-back messages. Safe to run repeatedly."""
    try:
        await require_running(session, outlet.id)
    except Conflict:
        return 0
    live = await session.scalars(
        select(Journey).where(Journey.outlet_id == outlet.id, Journey.active.is_(True))
    )
    rails = await load_guardrails(session, outlet)
    today, total = utcnow().date(), 0
    for journey in live:
        template, prefix, _ = JOURNEYS[journey.kind]
        people = await segments.audience(session, outlet.id, _journey_rules(journey))
        fresh = []
        for customer in people:
            period = _period(journey.kind, customer, today)
            done = await session.scalar(
                select(JourneyRun.id).where(
                    JourneyRun.journey_id == journey.id,
                    JourneyRun.customer_id == customer.id,
                    JourneyRun.period == period,
                )
            )
            if not done:
                session.add(
                    JourneyRun(
                        outlet_id=outlet.id,
                        journey_id=journey.id,
                        customer_id=customer.id,
                        period=period,
                    )
                )
                fresh.append(customer)
        if not fresh:
            continue
        offer = await offers.get_or_create_daily(
            session,
            outlet.id,
            prefix=prefix,
            kind=journey.offer_kind,
            value=journey.offer_value,
            valid_days=journey.valid_days,
            description=f"{journey.kind} journey",
        )
        queued, _ = await send_to(
            session,
            outlet,
            fresh,
            template=template,
            values_for=lambda c, j=journey, o=offer: offer_values(outlet, c, j.message, o),
            campaign_id=None,
            rails=rails,
        )
        total += queued
    return total


async def run_journeys_for(session: AsyncSession, outlet: Outlet) -> int:
    return await run_journeys(session, outlet)
