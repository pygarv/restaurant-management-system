"""Queueing, sending and reacting to delivery receipts."""

from __future__ import annotations

import hashlib
import hmac
import logging
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core import flags, hooks
from app.core.errors import Unauthorized
from app.core.models import Outlet
from app.core.phone import normalize_phone
from app.core.security import decrypt, encrypt, keyed_hash
from app.customers import service as customers
from app.customers.models import Customer
from app.db import after_commit, get_sessionmaker, utcnow
from app.floor.models import Reservation
from app.messaging.channels import get_channel
from app.messaging.models import OutboundMessage
from app.messaging.templates import get_template

log = logging.getLogger("rms.messaging")
MAX_ATTEMPTS = 3
STALE_SENDING = timedelta(minutes=5)
RANK = {"queued": 0, "sending": 1, "sent": 2, "delivered": 3, "read": 4}


# ---- queueing ----------------------------------------------------------------------------------


def customer_phone(customer: Customer) -> str:
    return decrypt(customer.phone_enc)


async def enqueue(
    session: AsyncSession,
    outlet_id: uuid.UUID,
    phone: str,
    template: str,
    values: dict[str, str],
    *,
    customer: Customer | None = None,
    campaign_id: uuid.UUID | None = None,
    when: datetime | None = None,
    needs_consent: bool | None = None,
    send_soon: bool = False,
    skip_reason: str | None = None,
) -> OutboundMessage:
    """Queue a message. Marketing, and anything tied to a customer who must agree, is skipped
    unless the customer has opted in."""
    tpl = get_template(template)
    tpl.render(values)
    if needs_consent is None:
        needs_consent = tpl.category == "marketing"
    row = OutboundMessage(
        outlet_id=outlet_id,
        customer_id=customer.id if customer else None,
        campaign_id=campaign_id,
        to_enc=encrypt(normalize_phone(phone)),
        template=tpl.name,
        category=tpl.category,
        params=values,
        scheduled_at=when or utcnow(),
    )
    if needs_consent and (customer is None or customer.erased or not customer.whatsapp_opt_in):
        row.status, row.skip_reason = "skipped", "no_consent"
    elif skip_reason:
        row.status, row.skip_reason = "skipped", skip_reason
    elif tpl.category == "marketing":
        row.cost = int(
            await flags.get_setting(session, outlet_id, "campaigns.cost_per_message_paise")
        )
    session.add(row)
    await session.flush()
    if send_soon and row.status == "queued":
        after_commit(session, lambda: send_by_ids([row.id]))
    return row


async def send_by_ids(ids: list[uuid.UUID]) -> None:
    """Send right after a request commits, for things people wait on such as a code.
    A failure here is not an error for the request; the periodic job picks it up."""
    try:
        async with get_sessionmaker()() as session:
            await send_batch(session, only=ids)
            await session.commit()
    except Exception:
        log.exception("immediate send failed; the queue job will retry")


# ---- sending -----------------------------------------------------------------------------------


async def send_batch(
    session: AsyncSession, limit: int = 50, only: list[uuid.UUID] | None = None
) -> int:
    """Send queued messages that are due. Returns how many were attempted."""
    now = utcnow()
    for stuck in await session.scalars(
        select(OutboundMessage).where(
            OutboundMessage.status == "sending",
            OutboundMessage.sent_at.is_(None),
            OutboundMessage.scheduled_at < now - STALE_SENDING,
        )
    ):
        stuck.status = "queued"
    q = (
        select(OutboundMessage)
        .where(OutboundMessage.status == "queued", OutboundMessage.scheduled_at <= now)
        .order_by(OutboundMessage.scheduled_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    if only:
        q = q.where(OutboundMessage.id.in_(only))
    rows = list(await session.scalars(q))
    channel = get_channel()
    for row in rows:
        row.attempts += 1
        result = await channel.send(
            decrypt(row.to_enc),
            get_template(row.template),
            {k: str(v) for k, v in row.params.items()},
        )
        if result.ok:
            row.status, row.provider_id, row.sent_at, row.error = (
                "sent",
                result.provider_id,
                utcnow(),
                None,
            )
        elif result.retry and row.attempts < MAX_ATTEMPTS:
            row.error = result.error
            row.scheduled_at = utcnow() + timedelta(minutes=2**row.attempts)
        else:
            row.status, row.error = "failed", result.error
    return len(rows)


# ---- delivery receipts and replies -------------------------------------------------------------


def verify_signature(body: bytes, header: str | None) -> None:
    secret = get_settings().whatsapp_app_secret
    if secret is None:
        if get_settings().env == "prod":
            raise Unauthorized("Webhook signing secret is not configured")
        return
    expected = (
        "sha256=" + hmac.new(secret.get_secret_value().encode(), body, hashlib.sha256).hexdigest()
    )
    if not header or not hmac.compare_digest(header, expected):
        raise Unauthorized("Bad webhook signature")


async def apply_status(session: AsyncSession, status: dict[str, Any]) -> None:
    row = await session.scalar(
        select(OutboundMessage).where(OutboundMessage.provider_id == status.get("id"))
    )
    if row is None:
        return
    state = str(status.get("status"))
    stamp = utcnow()
    if state == "failed":
        errors = status.get("errors") or [{}]
        row.status, row.error = (
            "failed",
            str(errors[0].get("title") or errors[0].get("message"))[:300],
        )
    elif state in RANK and RANK[state] > RANK.get(row.status, 0):
        row.status = state
        if state == "delivered":
            row.delivered_at = stamp
        if state == "read":
            row.read_at = stamp
            row.delivered_at = row.delivered_at or stamp


STOP_WORDS = {"stop", "unsubscribe", "cancel", "opt out", "optout"}
START_WORDS = {"start", "subscribe", "unstop"}


async def apply_inbound(session: AsyncSession, message: dict[str, Any]) -> None:
    """A customer replied. STOP withdraws consent on every outlet that knows the number."""
    text = str((message.get("text") or {}).get("body") or "").strip().lower()
    sender = str(message.get("from") or "")
    if not sender or (text not in STOP_WORDS and text not in START_WORDS):
        return
    phone = "+" + sender.lstrip("+")
    granted = text in START_WORDS
    for customer in await session.scalars(
        select(Customer).where(Customer.phone_hash == keyed_hash(phone), Customer.erased.is_(False))
    ):
        if customer.whatsapp_opt_in != granted:
            await customers.set_consent(
                session, customer, granted, "stop_reply" if not granted else "start_reply"
            )


async def handle_webhook(session: AsyncSession, payload: dict[str, Any]) -> None:
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for status in value.get("statuses", []):
                await apply_status(session, status)
            for message in value.get("messages", []):
                await apply_inbound(session, message)


# ---- triggers ----------------------------------------------------------------------------------


async def _restaurant_name(session: AsyncSession, outlet_id: uuid.UUID) -> str:
    outlet = await session.get(Outlet, outlet_id)
    return outlet.name if outlet else "us"


@hooks.on("customer.otp_requested")
async def send_otp(session: AsyncSession, *, customer: Customer, phone: str, code: str) -> None:
    name = await _restaurant_name(session, customer.outlet_id)
    await enqueue(
        session,
        customer.outlet_id,
        phone,
        "otp_code",
        {"code": code, "restaurant": name},
        customer=customer,
        send_soon=True,
    )


async def _send_confirmation(session: AsyncSession, reservation: Reservation) -> None:
    outlet = await session.get(Outlet, reservation.outlet_id)
    from zoneinfo import ZoneInfo

    zone = ZoneInfo(outlet.timezone if outlet else "Asia/Kolkata")
    when = reservation.starts_at.astimezone(zone).strftime("%a %d %b, %I:%M %p")
    await enqueue(
        session,
        reservation.outlet_id,
        decrypt(reservation.phone_enc),
        "reservation_confirmed",
        {
            "name": reservation.name,
            "guests": str(reservation.guests),
            "restaurant": outlet.name if outlet else "us",
            "when": when,
        },
        send_soon=True,
    )


@hooks.on("reservation.created")
async def confirmation_on_create(session: AsyncSession, *, reservation: Reservation) -> None:
    if reservation.status == "confirmed":
        await _send_confirmation(session, reservation)


@hooks.on("reservation.confirmed")
async def confirmation_on_confirm(session: AsyncSession, *, reservation: Reservation) -> None:
    await _send_confirmation(session, reservation)


async def queue_reminders(session: AsyncSession, outlet_id: uuid.UUID, ahead_hours: int = 2) -> int:
    from zoneinfo import ZoneInfo

    outlet = await session.get(Outlet, outlet_id)
    zone = ZoneInfo(outlet.timezone if outlet else "Asia/Kolkata")
    now = utcnow()
    rows = list(
        await session.scalars(
            select(Reservation).where(
                Reservation.outlet_id == outlet_id,
                Reservation.status == "confirmed",
                Reservation.reminder_sent_at.is_(None),
                Reservation.starts_at > now,
                Reservation.starts_at <= now + timedelta(hours=ahead_hours),
            )
        )
    )
    for row in rows:
        await enqueue(
            session,
            outlet_id,
            decrypt(row.phone_enc),
            "reservation_reminder",
            {
                "name": row.name,
                "restaurant": outlet.name if outlet else "us",
                "time": row.starts_at.astimezone(zone).strftime("%I:%M %p"),
            },
        )
        row.reminder_sent_at = now
    return len(rows)


@hooks.on("bill.paid")
async def thank_after_visit(session: AsyncSession, *, bill: Any) -> None:
    """A thank-you with the review link, half an hour after paying, only if the guest opted in."""
    if not bill.customer_id:
        return
    customer = await session.get(Customer, bill.customer_id)
    if customer is None or customer.erased or not customer.whatsapp_opt_in:
        return
    link = (
        str(await flags.get_setting(session, bill.outlet_id, "google_review_link"))
        or get_settings().public_base_url
    )
    await enqueue(
        session,
        bill.outlet_id,
        decrypt(customer.phone_enc),
        "visit_thanks",
        {
            "restaurant": await _restaurant_name(session, bill.outlet_id),
            "name": customer.name or "there",
            "link": link,
        },
        customer=customer,
        needs_consent=True,
        when=utcnow() + timedelta(minutes=30),
    )
