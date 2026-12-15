"""WhatsApp alerts to the owner for things that need a person. Off until owner_phone is set."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing.models import Payment
from app.core import flags, hooks
from app.core.models import Outlet
from app.db import utcnow
from app.inventory.models import Ingredient
from app.messaging import service as messaging
from app.messaging.models import OutboundMessage
from app.orders.models import Order, OrderItem
from app.reports import queries

REPEAT_AFTER = timedelta(hours=12)


def rupees(paise: int) -> str:
    return f"₹{paise / 100:,.0f}"


async def notify_owner(session: AsyncSession, outlet_id: uuid.UUID, text: str) -> None:
    """Queue one alert. The same text is not sent again within 12 hours."""
    phone = str(await flags.get_setting(session, outlet_id, "owner_phone") or "").strip()
    if not phone:
        return
    recent = await session.scalar(
        select(OutboundMessage.id).where(
            OutboundMessage.outlet_id == outlet_id,
            OutboundMessage.template == "owner_alert",
            OutboundMessage.params["text"].astext == text,
            OutboundMessage.created_at >= utcnow() - REPEAT_AFTER,
        )
    )
    outlet = await session.get(Outlet, outlet_id)
    if recent or outlet is None:
        return
    await messaging.enqueue(
        session,
        outlet_id,
        phone,
        "owner_alert",
        {"restaurant": outlet.name, "text": text},
        send_soon=True,
    )


@hooks.on("stock.low")
async def on_low_stock(session: AsyncSession, *, ingredient: Ingredient) -> None:
    left = f"{ingredient.stock.normalize():f}"
    await notify_owner(
        session,
        ingredient.outlet_id,
        f"Low stock: {ingredient.name}, {left} {ingredient.unit} left.",
    )


@hooks.on("print.failed")
async def on_print_failed(session: AsyncSession, *, outlet_id: uuid.UUID, title: str) -> None:
    await notify_owner(session, outlet_id, f"A print job failed: {title}. Check the printer.")


@hooks.on("payment.orphaned")
async def on_orphan_payment(session: AsyncSession, *, payment: Payment) -> None:
    text = (
        f"A payment of {rupees(payment.amount)} arrived for a bill that was already closed. "
        "Please check it."
    )
    await notify_owner(session, payment.outlet_id, text)


@hooks.on("day.closed")
async def on_day_closed(session: AsyncSession, *, outlet_id: uuid.UUID, day: date) -> None:
    outlet = await session.get(Outlet, outlet_id)
    if outlet is None:
        return
    bills, total = await queries.day_total(session, outlet, day)
    await notify_owner(
        session, outlet_id, f"{day:%d %b} is closed: {bills} bills, {rupees(total)} in sales."
    )


@hooks.on("feedback.received")
async def on_feedback(session: AsyncSession, *, feedback: Any) -> None:
    if feedback.rating > 2:
        return
    said = f' They wrote: "{feedback.comment[:100]}"' if feedback.comment else ""
    await notify_owner(
        session, feedback.outlet_id, f"A guest gave {feedback.rating} out of 5.{said}"
    )


@hooks.on("order.placed")
async def on_big_order(session: AsyncSession, *, order: Order, items: list[OrderItem]) -> None:
    limit = int(await flags.get_setting(session, order.outlet_id, "large_order_alert_paise"))
    total = sum(i.line_total for i in items)
    if limit > 0 and total >= limit:
        await notify_owner(
            session, order.outlet_id, f"Large order #{order.number}: {rupees(total)}."
        )
