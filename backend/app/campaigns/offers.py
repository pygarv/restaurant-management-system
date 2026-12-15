"""Offer codes: validation, applying to a bill, and keeping redemptions in step with the bill."""

from __future__ import annotations

import uuid
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing import service as billing
from app.billing.models import Bill, BillDiscount
from app.campaigns.models import Offer, OfferRedemption
from app.core import hooks
from app.core.errors import Conflict, NotFound, Unprocessable
from app.db import utcnow


def normalize_code(code: str) -> str:
    return "".join(code.split()).upper()


async def create_offer(
    session: AsyncSession,
    outlet_id: uuid.UUID,
    *,
    code: str,
    kind: str,
    value: int,
    description: str = "",
    min_bill: int = 0,
    max_discount: int | None = None,
    valid_from: date | None = None,
    valid_till: date | None = None,
    max_redemptions: int | None = None,
    per_customer: int = 1,
) -> Offer:
    code = normalize_code(code)
    if kind not in ("percent", "amount"):
        raise Unprocessable("Offer kind must be percent or amount")
    if kind == "percent" and not 0 < value <= 10000:
        raise Unprocessable("A percent offer must be between 0 and 100%")
    if kind == "amount" and value <= 0:
        raise Unprocessable("An amount offer must be more than zero")
    if valid_from and valid_till and valid_till < valid_from:
        raise Unprocessable("The offer ends before it starts")
    taken = await session.scalar(
        select(Offer.id).where(Offer.outlet_id == outlet_id, Offer.code == code)
    )
    if taken:
        raise Conflict("That code is already in use", code="code_taken")
    offer = Offer(
        outlet_id=outlet_id,
        code=code,
        description=description,
        kind=kind,
        value=value,
        min_bill=min_bill,
        max_discount=max_discount,
        valid_from=valid_from,
        valid_till=valid_till,
        max_redemptions=max_redemptions,
        per_customer=per_customer,
    )
    session.add(offer)
    await session.flush()
    return offer


async def get_or_create_daily(
    session: AsyncSession,
    outlet_id: uuid.UUID,
    *,
    prefix: str,
    kind: str,
    value: int,
    valid_days: int,
    description: str,
) -> Offer:
    """One shared code per journey and day, for example BDAY261216."""
    today = utcnow().date()
    code = f"{prefix}{today:%y%m%d}"
    existing = await session.scalar(
        select(Offer).where(Offer.outlet_id == outlet_id, Offer.code == code)
    )
    if existing:
        return existing
    return await create_offer(
        session,
        outlet_id,
        code=code,
        kind=kind,
        value=value,
        description=description,
        valid_from=today,
        valid_till=today + timedelta(days=valid_days),
    )


def discount_amount(offer: Offer, bill: Bill) -> int:
    room = bill.net - bill.discount
    amount = offer.value if offer.kind == "amount" else bill.net * offer.value // 10000
    if offer.max_discount is not None:
        amount = min(amount, offer.max_discount)
    return max(min(amount, room), 0)


async def _used(
    session: AsyncSession, offer_id: uuid.UUID, customer_id: uuid.UUID | None
) -> tuple[int, int]:
    q = (
        select(func.count())
        .select_from(OfferRedemption)
        .where(OfferRedemption.offer_id == offer_id)
    )
    total = int(await session.scalar(q) or 0)
    mine = 0
    if customer_id:
        mine = int(await session.scalar(q.where(OfferRedemption.customer_id == customer_id)) or 0)
    return total, mine


async def apply_code(session: AsyncSession, bill: Bill, code: str) -> BillDiscount:
    """Take an offer off an open bill. The customer must already be on the bill."""
    offer = await session.scalar(
        select(Offer).where(Offer.outlet_id == bill.outlet_id, Offer.code == normalize_code(code))
    )
    if offer is None or not offer.active:
        raise NotFound("That code is not valid", code="offer_invalid")
    if bill.customer_id is None:
        raise Conflict("Add the customer's phone number to the bill first", code="customer_needed")
    today = utcnow().date()
    if (offer.valid_from and today < offer.valid_from) or (
        offer.valid_till and today > offer.valid_till
    ):
        raise Unprocessable("That code is not valid today", code="offer_expired")
    if bill.net < offer.min_bill:
        raise Unprocessable(
            f"This code needs a bill of at least ₹{offer.min_bill // 100}", code="offer_min_bill"
        )
    total, mine = await _used(session, offer.id, bill.customer_id)
    if offer.max_redemptions is not None and total >= offer.max_redemptions:
        raise Unprocessable("That code has been used up", code="offer_used_up")
    if mine >= offer.per_customer:
        raise Unprocessable("You have already used that code", code="offer_already_used")
    amount = discount_amount(offer, bill)
    if amount <= 0:
        raise Unprocessable("That code takes nothing off this bill", code="offer_no_value")
    discount = await billing.add_discount(
        session,
        bill,
        mode="amount",
        value=amount,
        reason=f"Offer {offer.code}",
        kind="offer",
        source_ref=offer.code,
    )
    session.add(
        OfferRedemption(
            outlet_id=bill.outlet_id,
            offer_id=offer.id,
            customer_id=bill.customer_id,
            bill_id=bill.id,
            amount=amount,
        )
    )
    await session.flush()
    return discount


async def _redemptions(session: AsyncSession, bill_id: uuid.UUID) -> list[OfferRedemption]:
    return list(
        await session.scalars(select(OfferRedemption).where(OfferRedemption.bill_id == bill_id))
    )


@hooks.on("bill.discount_removed")
async def release_on_discount_removed(
    session: AsyncSession, *, bill: Bill, discount: BillDiscount
) -> None:
    if discount.kind != "offer":
        return
    offer = await session.scalar(
        select(Offer).where(Offer.outlet_id == bill.outlet_id, Offer.code == discount.source_ref)
    )
    for row in await _redemptions(session, bill.id):
        if offer and row.offer_id == offer.id:
            await session.delete(row)


@hooks.on("bill.paid")
async def confirm_on_paid(session: AsyncSession, *, bill: Bill) -> None:
    for row in await _redemptions(session, bill.id):
        row.paid_at = row.paid_at or utcnow()


@hooks.on("bill.voided")
async def release_on_void(session: AsyncSession, *, bill: Bill, **_: object) -> None:
    for row in await _redemptions(session, bill.id):
        await session.delete(row)
