"""Customers, consent, points and wallet. Balances change only through the ledgers."""

from __future__ import annotations

import contextlib
import secrets
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import ColumnElement, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing import service as billing
from app.billing.models import Bill, BillDiscount, Payment
from app.config import get_settings
from app.core import flags, hooks
from app.core.errors import Conflict, NotFound, TooManyRequests, Unprocessable
from app.core.phone import mask_phone, normalize_phone
from app.core.security import decrypt, digest, encrypt, keyed_hash
from app.customers import schemas as s
from app.customers.models import (
    ConsentEvent,
    Customer,
    PhoneOtp,
    PointsLedger,
    SessionVerification,
    WalletLedger,
)
from app.db import commit, utcnow
from app.floor.models import Reservation, SeatingSession

OTP_MINUTES = 10
OTP_MAX_ATTEMPTS = 5
OTP_RESEND_SECONDS = 60


# ---- customers ---------------------------------------------------------------------------------


async def get_customer(
    session: AsyncSession, outlet_id: uuid.UUID, customer_id: uuid.UUID, *, lock: bool = False
) -> Customer:
    row = await session.get(Customer, customer_id, with_for_update=lock)
    if row is None or row.outlet_id != outlet_id or row.merged_into or row.erased:
        raise NotFound("Customer not found")
    return row


async def find_by_phone(session: AsyncSession, outlet_id: uuid.UUID, phone: str) -> Customer | None:
    return await session.scalar(
        select(Customer).where(
            Customer.outlet_id == outlet_id,
            Customer.phone_hash == keyed_hash(normalize_phone(phone)),
            Customer.merged_into.is_(None),
        )
    )


async def upsert_customer(
    session: AsyncSession,
    outlet_id: uuid.UUID,
    phone: str,
    *,
    name: str | None = None,
    opt_in: bool | None = None,
    source: str = "staff",
) -> Customer:
    """Find the customer by phone or create one. Consent only ever changes on an explicit answer."""
    number = normalize_phone(phone)
    row = await find_by_phone(session, outlet_id, number)
    if row is None:
        row = Customer(
            outlet_id=outlet_id,
            name=name.strip() if name else None,
            phone_enc=encrypt(number),
            phone_hash=keyed_hash(number),
        )
        session.add(row)
        await session.flush()
    elif name and not row.name:
        row.name = name.strip()
    if opt_in is not None and opt_in != row.whatsapp_opt_in:
        await set_consent(session, row, opt_in, source)
    return row


async def set_consent(
    session: AsyncSession, customer: Customer, granted: bool, source: str
) -> None:
    customer.whatsapp_opt_in = granted
    session.add(
        ConsentEvent(
            outlet_id=customer.outlet_id,
            customer_id=customer.id,
            granted=granted,
            source=source,
        )
    )
    await hooks.fire("customer.consent_changed", session, customer=customer, granted=granted)


def tier_for(spend: int, tiers: list[dict[str, Any]]) -> str | None:
    best = None
    for tier in sorted(tiers, key=lambda t: t["min_spend"]):
        if spend >= tier["min_spend"]:
            best = str(tier["name"])
    return best


async def customer_out(session: AsyncSession, row: Customer, *, full_phone: bool) -> s.CustomerOut:
    tiers = await flags.get_setting(session, row.outlet_id, "loyalty.tiers")
    phone = decrypt(row.phone_enc)
    return s.CustomerOut(
        id=row.id,
        name=row.name,
        phone=phone if full_phone else mask_phone(phone),
        email=row.email,
        birthday=row.birthday,
        anniversary=row.anniversary,
        notes=row.notes,
        tags=row.tags,
        whatsapp_opt_in=row.whatsapp_opt_in,
        points=row.points,
        wallet=row.wallet,
        tier=tier_for(row.lifetime_spend, tiers),
        visits=row.visits,
        lifetime_spend=row.lifetime_spend,
        first_visit_at=row.first_visit_at,
        last_visit_at=row.last_visit_at,
        created_at=row.created_at,
    )


async def search(
    session: AsyncSession, outlet_id: uuid.UUID, q: str | None, limit: int, offset: int
) -> tuple[list[Customer], int]:
    where = [
        Customer.outlet_id == outlet_id,
        Customer.merged_into.is_(None),
        Customer.erased.is_(False),
    ]
    if q:
        clauses: list[ColumnElement[bool]] = [Customer.name.ilike(f"%{q.strip()}%")]
        digits = "".join(c for c in q if c.isdigit())
        if len(digits) >= 8:
            with contextlib.suppress(Unprocessable):
                clauses.append(Customer.phone_hash == keyed_hash(normalize_phone(q)))
        where.append(or_(*clauses))
    total = await session.scalar(select(func.count()).select_from(Customer).where(*where))
    rows = await session.scalars(
        select(Customer)
        .where(*where)
        .order_by(Customer.last_visit_at.desc().nulls_last(), Customer.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(rows), total or 0


async def erase(session: AsyncSession, customer: Customer) -> None:
    """Right to erasure: remove what identifies the person, keep anonymous totals."""
    customer.name, customer.email, customer.notes = None, None, None
    customer.birthday = customer.anniversary = None
    customer.tags = []
    customer.phone_enc = encrypt("erased")
    customer.phone_hash = secrets.token_hex(32)
    customer.erased = True
    await set_consent(session, customer, False, "erasure")


async def merge(
    session: AsyncSession, outlet_id: uuid.UUID, source_id: uuid.UUID, target_id: uuid.UUID
) -> Customer:
    if source_id == target_id:
        raise Unprocessable("Choose two different customers")
    first, second = sorted([source_id, target_id])
    locked = {
        c.id: c
        for c in [
            await get_customer(session, outlet_id, first, lock=True),
            await get_customer(session, outlet_id, second, lock=True),
        ]
    }
    source, target = locked[source_id], locked[target_id]
    for ledger in (PointsLedger, WalletLedger, ConsentEvent):
        await session.execute(
            update(ledger).where(ledger.customer_id == source.id).values(customer_id=target.id)
        )
    for model in (Bill, Reservation, SeatingSession):
        await session.execute(
            update(model).where(model.customer_id == source.id).values(customer_id=target.id)
        )
    target.points += source.points
    target.wallet += source.wallet
    target.visits += source.visits
    target.lifetime_spend += source.lifetime_spend
    target.name = target.name or source.name
    target.email = target.email or source.email
    target.birthday = target.birthday or source.birthday
    target.whatsapp_opt_in = target.whatsapp_opt_in and source.whatsapp_opt_in
    firsts = [d for d in (target.first_visit_at, source.first_visit_at) if d]
    lasts = [d for d in (target.last_visit_at, source.last_visit_at) if d]
    target.first_visit_at = min(firsts) if firsts else None
    target.last_visit_at = max(lasts) if lasts else None
    source.points = source.wallet = 0
    source.merged_into = target.id
    await hooks.fire("customer.merged", session, source=source, target=target)
    return target


# ---- points ------------------------------------------------------------------------------------


async def add_points(
    session: AsyncSession,
    customer: Customer,
    delta: int,
    reason: str,
    *,
    ref: tuple[str, str] | None = None,
    note: str | None = None,
) -> PointsLedger:
    """Change the balance. Gains get an expiry; losses use the oldest points first."""
    if customer.points + delta < 0:
        raise Unprocessable("Not enough points")
    expiry_days = int(await flags.get_setting(session, customer.outlet_id, "loyalty.expiry_days"))
    row = PointsLedger(
        outlet_id=customer.outlet_id,
        customer_id=customer.id,
        delta=delta,
        balance_after=customer.points + delta,
        reason=reason,
        ref_type=ref[0] if ref else None,
        ref_id=ref[1] if ref else None,
        note=note,
    )
    if delta > 0:
        row.remaining = delta
        row.expires_at = utcnow() + timedelta(days=expiry_days) if expiry_days else None
    else:
        await consume_points(session, customer.id, -delta)
    customer.points += delta
    session.add(row)
    await session.flush()
    return row


async def consume_points(session: AsyncSession, customer_id: uuid.UUID, amount: int) -> None:
    rows = await session.scalars(
        select(PointsLedger)
        .where(PointsLedger.customer_id == customer_id, PointsLedger.remaining > 0)
        .order_by(PointsLedger.expires_at.asc().nulls_last(), PointsLedger.id)
        .with_for_update()
    )
    left = amount
    for row in rows:
        take = min(row.remaining, left)
        row.remaining -= take
        left -= take
        if not left:
            return


async def expire_points(session: AsyncSession, outlet_id: uuid.UUID) -> int:
    """Remove points past their expiry date. Run daily."""
    rows = (
        await session.scalars(
            select(PointsLedger).where(
                PointsLedger.outlet_id == outlet_id,
                PointsLedger.remaining > 0,
                PointsLedger.expires_at < utcnow(),
            )
        )
    ).all()
    lost: dict[uuid.UUID, int] = {}
    for row in rows:
        lost[row.customer_id] = lost.get(row.customer_id, 0) + row.remaining
        row.remaining = 0
    for customer_id, points in lost.items():
        customer = await session.get(Customer, customer_id, with_for_update=True)
        if customer is None:
            continue
        points = min(points, customer.points)
        customer.points -= points
        session.add(
            PointsLedger(
                outlet_id=outlet_id,
                customer_id=customer_id,
                delta=-points,
                balance_after=customer.points,
                reason="expire",
            )
        )
    return len(lost)


# ---- wallet ------------------------------------------------------------------------------------


async def add_wallet(
    session: AsyncSession,
    customer: Customer,
    delta: int,
    reason: str,
    *,
    method: str | None = None,
    ref: tuple[str, str] | None = None,
    note: str | None = None,
    by: uuid.UUID | None = None,
) -> WalletLedger:
    if customer.wallet + delta < 0:
        raise Unprocessable("Not enough wallet balance")
    customer.wallet += delta
    row = WalletLedger(
        outlet_id=customer.outlet_id,
        customer_id=customer.id,
        delta=delta,
        balance_after=customer.wallet,
        reason=reason,
        method=method,
        ref_type=ref[0] if ref else None,
        ref_id=ref[1] if ref else None,
        note=note,
        created_by=by,
    )
    session.add(row)
    await session.flush()
    return row


async def topup(
    session: AsyncSession, customer: Customer, amount: int, method: str, by: uuid.UUID
) -> None:
    await flags.require_flag(session, customer.outlet_id, "wallet")
    bonus_pct = int(
        await flags.get_setting(session, customer.outlet_id, "wallet.topup_bonus_percent")
    )
    await add_wallet(session, customer, amount, "topup", method=method, by=by)
    bonus = amount * bonus_pct // 100
    if bonus:
        await add_wallet(
            session, customer, bonus, "bonus", note=f"{bonus_pct}% top-up bonus", by=by
        )


async def pay_from_wallet(
    session: AsyncSession, bill: Bill, customer: Customer, amount: int | None
) -> Payment:
    await flags.require_flag(session, bill.outlet_id, "wallet")
    due = billing.balance(bill)
    amount = min(amount or min(due, customer.wallet), due)
    if due <= 0:
        raise Conflict("Nothing left to pay")
    if amount <= 0:
        raise Unprocessable("Not enough wallet balance")
    payment = await billing.record_payment(session, bill, method="wallet", amount=amount)
    await add_wallet(session, customer, -amount, "spend", ref=("payment", str(payment.id)))
    return payment


# ---- redeem points on a bill -------------------------------------------------------------------


async def redeem_points(
    session: AsyncSession, bill: Bill, customer: Customer, points: int
) -> BillDiscount:
    await flags.require_flag(session, bill.outlet_id, "loyalty")
    minimum = int(await flags.get_setting(session, bill.outlet_id, "loyalty.min_redeem_points"))
    rate = int(await flags.get_setting(session, bill.outlet_id, "loyalty.paise_per_point"))
    if points < minimum:
        raise Unprocessable(f"Redeem at least {minimum} points")
    if points > customer.points:
        raise Unprocessable("Not enough points")
    room = bill.net - bill.discount
    if points * rate > room:
        raise Unprocessable("That is more than the bill can take off")
    discount = await billing.add_discount(
        session,
        bill,
        mode="amount",
        value=points * rate,
        reason=f"{points} loyalty points",
        kind="points",
        source_ref=str(points),
    )
    await add_points(session, customer, -points, "redeem", ref=("bill", str(bill.id)))
    return discount


async def _restore_points(session: AsyncSession, bill: Bill, discount: BillDiscount) -> None:
    if bill.customer_id is None:
        return
    customer = await session.get(Customer, bill.customer_id, with_for_update=True)
    if customer and discount.kind == "points" and discount.source_ref:
        await add_points(
            session, customer, int(discount.source_ref), "restore", ref=("bill", str(bill.id))
        )


@hooks.on("bill.discount_removed")
async def restore_on_discount_removed(
    session: AsyncSession, *, bill: Bill, discount: BillDiscount
) -> None:
    await _restore_points(session, bill, discount)


# ---- earning and stats -------------------------------------------------------------------------


async def _earned(session: AsyncSession, bill: Bill) -> PointsLedger | None:
    return await session.scalar(
        select(PointsLedger).where(
            PointsLedger.ref_type == "bill",
            PointsLedger.ref_id == str(bill.id),
            PointsLedger.reason == "earn",
        )
    )


@hooks.on("bill.paid")
async def earn_on_paid(session: AsyncSession, *, bill: Bill) -> None:
    if not bill.customer_id or await _earned(session, bill):
        return
    customer = await session.get(Customer, bill.customer_id, with_for_update=True)
    if customer is None:
        return
    now = utcnow()
    customer.visits += 1
    customer.lifetime_spend += bill.total
    customer.first_visit_at = customer.first_visit_at or now
    customer.last_visit_at = now
    if await flags.is_enabled(session, bill.outlet_id, "loyalty"):
        per_rupee = int(
            await flags.get_setting(session, bill.outlet_id, "loyalty.points_per_rupee")
        )
        points = (bill.taxable // 100) * per_rupee
        # Zero-point earns are still logged so the visit is counted once.
        await add_points(session, customer, points, "earn", ref=("bill", str(bill.id)))


@hooks.on("bill.voided")
async def reverse_on_void(session: AsyncSession, *, bill: Bill, **_: object) -> None:
    if not bill.customer_id:
        return
    customer = await session.get(Customer, bill.customer_id, with_for_update=True)
    if customer is None:
        return
    for discount in await session.scalars(
        select(BillDiscount).where(BillDiscount.bill_id == bill.id, BillDiscount.kind == "points")
    ):
        await _restore_points(session, bill, discount)
    earned = await _earned(session, bill)
    if earned:
        take = min(earned.delta, customer.points)
        if take:
            await add_points(session, customer, -take, "reverse", ref=("bill", str(bill.id)))
        customer.visits = max(customer.visits - 1, 0)
        customer.lifetime_spend = max(customer.lifetime_spend - bill.total, 0)
        earned.ref_type = "voided"  # so a later payment can earn again


@hooks.on("payment.refunded")
async def wallet_refund(
    session: AsyncSession, *, bill: Bill, payment: Payment, refund: Any
) -> None:
    if payment.method != "wallet" or not bill.customer_id:
        return
    customer = await session.get(Customer, bill.customer_id, with_for_update=True)
    if customer:
        await add_wallet(
            session, customer, refund.amount, "refund", ref=("payment", str(payment.id))
        )


@hooks.on("reservation.created")
async def customer_from_reservation(session: AsyncSession, *, reservation: Reservation) -> None:
    customer = await upsert_customer(
        session,
        reservation.outlet_id,
        decrypt(reservation.phone_enc),
        name=reservation.name,
        source="reservation",
    )
    reservation.customer_id = customer.id


@hooks.provide("day.cash_in")
async def cash_topups(session: AsyncSession, *, outlet_id: uuid.UUID, start: Any, end: Any) -> int:
    total = await session.scalar(
        select(func.coalesce(func.sum(WalletLedger.delta), 0)).where(
            WalletLedger.outlet_id == outlet_id,
            WalletLedger.reason == "topup",
            WalletLedger.method == "cash",
            WalletLedger.created_at >= start,
            WalletLedger.created_at < end,
        )
    )
    return int(total or 0)


# ---- attaching a customer to a visit -----------------------------------------------------------


async def attach_to_bill(
    session: AsyncSession, bill: Bill, sitting: SeatingSession, customer: Customer
) -> None:
    if bill.status in {"paid", "void"}:
        raise Conflict("This bill is already settled")
    if bill.customer_id and bill.customer_id != customer.id:
        await detach_points_discounts(session, bill)
    bill.customer_id = customer.id
    sitting.customer_id = customer.id


async def detach_points_discounts(session: AsyncSession, bill: Bill) -> None:
    for discount in await session.scalars(
        select(BillDiscount).where(BillDiscount.bill_id == bill.id, BillDiscount.kind == "points")
    ):
        await billing.remove_discount(session, bill, discount.id)


# ---- OTP ---------------------------------------------------------------------------------------


async def request_otp(
    session: AsyncSession, sitting: SeatingSession, customer: Customer
) -> str | None:
    recent = await session.scalar(
        select(func.max(PhoneOtp.created_at)).where(PhoneOtp.session_id == sitting.id)
    )
    if recent and recent > utcnow() - timedelta(seconds=OTP_RESEND_SECONDS):
        raise TooManyRequests("A code was just sent. Please wait a minute before asking again.")
    code = f"{secrets.randbelow(10**6):06d}"
    session.add(
        PhoneOtp(
            outlet_id=sitting.outlet_id,
            session_id=sitting.id,
            customer_id=customer.id,
            code_hash=digest(code),
            expires_at=utcnow() + timedelta(minutes=OTP_MINUTES),
        )
    )
    await session.flush()
    await hooks.fire(
        "customer.otp_requested",
        session,
        customer=customer,
        phone=decrypt(customer.phone_enc),
        code=code,
    )
    return code if get_settings().env != "prod" else None


async def verify_otp(
    session: AsyncSession, sitting: SeatingSession, customer: Customer, code: str
) -> None:
    otp = await session.scalar(
        select(PhoneOtp)
        .where(
            PhoneOtp.session_id == sitting.id,
            PhoneOtp.customer_id == customer.id,
            PhoneOtp.used.is_(False),
        )
        .order_by(PhoneOtp.created_at.desc())
        .with_for_update()
    )
    if otp is None or otp.expires_at < utcnow() or otp.attempts >= OTP_MAX_ATTEMPTS:
        raise Unprocessable("That code has expired. Please ask for a new one.")
    otp.attempts += 1
    if digest(code) != otp.code_hash:
        await commit(session)
        raise Unprocessable("That code is not right")
    otp.used = True
    if not await is_verified(session, sitting.id, customer.id):
        session.add(SessionVerification(session_id=sitting.id, customer_id=customer.id))


async def is_verified(session: AsyncSession, session_id: uuid.UUID, customer_id: uuid.UUID) -> bool:
    return (
        await session.scalar(
            select(SessionVerification.customer_id).where(
                SessionVerification.session_id == session_id,
                SessionVerification.customer_id == customer_id,
            )
        )
        is not None
    )
