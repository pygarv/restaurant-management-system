"""Billing logic: snapshot, totals, invoice, payments, refunds, void and day close."""

from __future__ import annotations

import contextlib
import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.billing import calc
from app.billing import schemas as s
from app.billing.models import (
    Bill,
    BillDiscount,
    BillItem,
    CreditNote,
    DayClose,
    Payment,
    Refund,
)
from app.billing.providers import get_provider
from app.core import flags, hooks
from app.core.errors import Conflict, NotFound, Unprocessable
from app.core.models import Outlet
from app.core.numbering import next_number
from app.core.realtime import emit
from app.core.timeutil import business_date, business_day_bounds, financial_year
from app.db import utcnow
from app.floor import service as floor
from app.floor.models import SeatingSession, Table
from app.orders import service as orders
from app.orders.models import Order, OrderItem
from app.printing import escpos
from app.printing import service as printing
from app.printing.models import PrintJob

MANUAL_METHODS = {"cash", "card", "upi", "other"}


def billing_channel(outlet_id: uuid.UUID) -> str:
    return f"outlet:{outlet_id}:billing"


# ---- lookups -----------------------------------------------------------------------------------


async def get_bill(
    session: AsyncSession, outlet_id: uuid.UUID, bill_id: uuid.UUID, *, lock: bool = False
) -> Bill:
    bill = await session.get(Bill, bill_id, with_for_update=lock)
    if bill is None or bill.outlet_id != outlet_id:
        raise NotFound("Bill not found")
    return bill


async def live_bill(session: AsyncSession, session_id: uuid.UUID) -> Bill | None:
    return await session.scalar(
        select(Bill).where(Bill.session_id == session_id, Bill.status != "void")
    )


async def bill_for_session(
    session: AsyncSession, outlet_id: uuid.UUID, sitting: SeatingSession
) -> Bill:
    """The one live bill of a visit; created on first use and refreshed while it is open."""
    bill = await live_bill(session, sitting.id)
    if bill is None:
        bill = Bill(outlet_id=outlet_id, session_id=sitting.id, customer_id=sitting.customer_id)
        session.add(bill)
        await session.flush()
    if bill.status == "open":
        await sync_items(session, bill)
        await recompute(session, bill)
    return bill


async def load_parts(
    session: AsyncSession, bill: Bill
) -> tuple[list[BillItem], list[BillDiscount], list[Payment]]:
    items = await session.scalars(
        select(BillItem).where(BillItem.bill_id == bill.id).order_by(BillItem.name, BillItem.id)
    )
    discounts = await session.scalars(
        select(BillDiscount)
        .where(BillDiscount.bill_id == bill.id)
        .order_by(BillDiscount.created_at)
    )
    payments = await session.scalars(
        select(Payment).where(Payment.bill_id == bill.id).order_by(Payment.created_at)
    )
    return list(items), list(discounts), list(payments)


# ---- snapshot and totals -----------------------------------------------------------------------


async def sync_items(session: AsyncSession, bill: Bill) -> None:
    """Bring the bill lines in line with the session's live order items."""
    live = {
        i.id: i
        for i in await session.scalars(
            select(OrderItem).where(
                OrderItem.outlet_id == bill.outlet_id,
                OrderItem.order_id.in_(orders_of(bill.session_id)),
                OrderItem.status != "cancelled",
            )
        )
    }
    existing = {
        b.order_item_id: b
        for b in await session.scalars(select(BillItem).where(BillItem.bill_id == bill.id))
        if b.order_item_id
    }
    for order_item_id, line in existing.items():
        if order_item_id not in live:
            await session.delete(line)
    for item_id, item in live.items():
        if item_id in existing:
            continue
        label = item.name + (f" ({item.variant_name})" if item.variant_name else "")
        extras = ", ".join(str(m["name"]) for m in item.modifiers)
        session.add(
            BillItem(
                bill_id=bill.id,
                order_item_id=item.id,
                name=f"{label} + {extras}" if extras else label,
                hsn_code=item.hsn_code,
                quantity=item.quantity,
                unit_price=item.unit_price + item.modifiers_total,
                gross=item.line_total,
                rate_bp=item.tax_rate_bp,
            )
        )
    await session.flush()


def orders_of(session_id: uuid.UUID) -> Select[uuid.UUID]:
    return select(Order.id).where(Order.session_id == session_id)


async def recompute(session: AsyncSession, bill: Bill) -> None:
    """Work out every figure from the active lines and the discounts. Open bills only."""
    if bill.status != "open":
        raise Conflict("An issued bill cannot change")
    items, discounts, _ = await load_parts(session, bill)
    active = [i for i in items if not i.voided]
    inclusive = bool(await flags.get_setting(session, bill.outlet_id, "prices_include_tax"))
    pct = Decimal(str(await flags.get_setting(session, bill.outlet_id, "service_charge_percent")))
    nets = sum(calc.net_of_tax(i.gross, i.rate_bp, inclusive) for i in active)
    for d in discounts:
        d.amount = calc.div_round(nets * d.value, 10000) if d.mode == "percent" else d.value
    result = calc.compute(
        [calc.LineIn(i.gross, i.rate_bp) for i in active],
        inclusive=inclusive,
        discount=sum(d.amount for d in discounts),
        service_charge_bp=int(pct * 100),
    )
    for item, line in zip(active, result.lines, strict=True):
        item.net, item.discount, item.service_charge = line.net, line.discount, line.service_charge
        item.taxable, item.cgst, item.sgst = line.taxable, line.cgst, line.sgst
    for item in items:
        if item.voided:
            item.net = item.discount = item.service_charge = item.taxable = 0
            item.cgst = item.sgst = 0
    bill.net, bill.discount, bill.service_charge = (
        result.net,
        result.discount,
        result.service_charge,
    )
    bill.taxable, bill.cgst, bill.sgst = result.taxable, result.cgst, result.sgst
    bill.round_off, bill.total = result.round_off, result.total


async def void_line(session: AsyncSession, bill: Bill, item_id: uuid.UUID, reason: str) -> None:
    line = await session.get(BillItem, item_id)
    if line is None or line.bill_id != bill.id:
        raise NotFound("Bill item not found")
    if bill.status != "open":
        raise Conflict("Items can only be removed before the invoice is issued")
    line.voided, line.void_reason = True, reason
    await recompute(session, bill)


async def add_discount(
    session: AsyncSession,
    bill: Bill,
    *,
    mode: str,
    value: int,
    reason: str,
    kind: str = "manual",
    source_ref: str | None = None,
    created_by: uuid.UUID | None = None,
) -> BillDiscount:
    """Used by the staff endpoint here and by offer codes and loyalty later."""
    if bill.status != "open":
        raise Conflict("Discounts can only be added before the invoice is issued")
    if mode == "percent" and value > 10000:
        raise Unprocessable("A discount cannot be more than 100%")
    row = BillDiscount(
        bill_id=bill.id,
        kind=kind,
        mode=mode,
        value=value,
        reason=reason,
        source_ref=source_ref,
        created_by=created_by,
    )
    session.add(row)
    await session.flush()
    await recompute(session, bill)
    return row


async def remove_discount(session: AsyncSession, bill: Bill, discount_id: uuid.UUID) -> None:
    row = await session.get(BillDiscount, discount_id)
    if row is None or row.bill_id != bill.id:
        raise NotFound("Discount not found")
    if bill.status != "open":
        raise Conflict("Discounts can only change before the invoice is issued")
    await hooks.fire("bill.discount_removed", session, bill=bill, discount=row)
    await session.delete(row)
    await session.flush()
    await recompute(session, bill)


# ---- issue -------------------------------------------------------------------------------------


async def issue(session: AsyncSession, bill: Bill) -> None:
    if bill.status != "open":
        raise Conflict("This bill is already issued")
    await sync_items(session, bill)
    await recompute(session, bill)
    items, _, _ = await load_parts(session, bill)
    if not [i for i in items if not i.voided]:
        raise Conflict("There is nothing to bill")
    waiting = await session.scalar(
        select(func.count())
        .select_from(OrderItem)
        .where(OrderItem.order_id.in_(orders_of(bill.session_id)), OrderItem.status == "placed")
    )
    if waiting:
        raise Conflict("Some dishes are still waiting to be accepted")
    outlet = await session.get(Outlet, bill.outlet_id)
    assert outlet is not None
    fy = financial_year(business_date(outlet.timezone))
    seq = await next_number(session, bill.outlet_id, f"invoice:{fy}")
    bill.invoice_seq, bill.invoice_number = seq, f"INV/{fy}/{seq:05d}"
    bill.seller = {
        "name": outlet.legal_name or outlet.name,
        "trade_name": outlet.name,
        "gstin": outlet.gstin,
        "address": outlet.address,
        "state_code": outlet.state_code,
    }
    bill.status, bill.issued_at = "issued", utcnow()
    await orders.set_session_orders_status(session, bill.session_id, "billed")
    await emit(
        session, bill.outlet_id, billing_channel(bill.outlet_id), "bill.issued", bill_event(bill)
    )
    await notify_guest(session, bill, "bill.updated")
    await hooks.fire("bill.issued", session, bill=bill)
    if await flags.is_enabled(session, bill.outlet_id, "printing"):
        await print_bill(session, bill)
    if bill.total == 0:
        await mark_paid(session, bill)


def bill_event(bill: Bill) -> dict[str, object]:
    return {"bill_id": str(bill.id), "status": bill.status, "total": bill.total, "paid": bill.paid}


async def notify_guest(session: AsyncSession, bill: Bill, type_: str) -> None:
    await emit(session, bill.outlet_id, f"session:{bill.session_id}", type_, bill_event(bill))


async def print_bill(session: AsyncSession, bill: Bill) -> PrintJob:
    items, _, _ = await load_parts(session, bill)
    table = await table_number(session, bill)
    payload = escpos.render_bill(bill, [i for i in items if not i.voided], table)
    return await printing.enqueue(
        session,
        bill.outlet_id,
        kind="bill",
        title=f"Bill {bill.invoice_number}",
        payload=payload,
        ref_id=bill.id,
    )


async def table_number(session: AsyncSession, bill: Bill) -> int | None:
    sitting = await session.get(SeatingSession, bill.session_id)
    table = await session.get(Table, sitting.table_id) if sitting else None
    return table.number if table else None


# ---- payments ----------------------------------------------------------------------------------


def balance(bill: Bill) -> int:
    return max(bill.total - bill.paid, 0)


async def pending_total(session: AsyncSession, bill: Bill) -> int:
    return int(
        await session.scalar(
            select(func.coalesce(func.sum(Payment.amount), 0)).where(
                Payment.bill_id == bill.id, Payment.status == "pending"
            )
        )
        or 0
    )


def require_payable(bill: Bill) -> None:
    if bill.status != "issued":
        raise Conflict(
            "Issue the bill first" if bill.status == "open" else f"This bill is {bill.status}"
        )


async def record_payment(
    session: AsyncSession,
    bill: Bill,
    *,
    method: str,
    amount: int,
    tip: int = 0,
    provider: str = "manual",
    reference: str | None = None,
    created_by: uuid.UUID | None = None,
) -> Payment:
    """Record money received at the counter. Also used by wallet and points payments later."""
    require_payable(bill)
    if amount > balance(bill):
        raise Unprocessable(f"The balance is only {balance(bill)} paise")
    payment = Payment(
        outlet_id=bill.outlet_id,
        bill_id=bill.id,
        method=method,
        provider=provider,
        amount=amount,
        tip=tip,
        reference=reference,
        created_by=created_by,
        completed_at=utcnow(),
    )
    session.add(payment)
    await session.flush()
    await apply_success(session, bill, payment)
    return payment


async def apply_success(session: AsyncSession, bill: Bill, payment: Payment) -> None:
    bill.paid += payment.amount
    bill.tips += payment.tip
    await emit(
        session,
        bill.outlet_id,
        billing_channel(bill.outlet_id),
        "payment.received",
        {**bill_event(bill), "payment_id": str(payment.id), "method": payment.method},
    )
    if bill.paid >= bill.total:
        await mark_paid(session, bill)
    else:
        await notify_guest(session, bill, "bill.updated")


async def mark_paid(session: AsyncSession, bill: Bill) -> None:
    bill.status, bill.paid_at = "paid", utcnow()
    await orders.set_session_orders_status(session, bill.session_id, "paid")
    await notify_guest(session, bill, "bill.paid")
    await hooks.fire("bill.paid", session, bill=bill)
    sitting = await session.get(SeatingSession, bill.session_id)
    if sitting and sitting.status == "open":
        await floor.close_session(session, bill.outlet_id, sitting)


async def start_online_payment(
    session: AsyncSession, bill: Bill, amount: int | None, tip: int
) -> tuple[Payment, str | None]:
    require_payable(bill)
    amount = amount or balance(bill)
    if amount > balance(bill):
        raise Unprocessable("That is more than the bill balance")
    name = str(await flags.get_setting(session, bill.outlet_id, "payments.provider"))
    provider = get_provider(name)
    if not provider.online:
        raise Conflict("Online payment is not set up for this restaurant")
    for old in await session.scalars(
        select(Payment).where(Payment.bill_id == bill.id, Payment.status == "pending")
    ):
        old.status, old.note = "failed", "Superseded by a newer attempt"
    payment = Payment(
        outlet_id=bill.outlet_id,
        bill_id=bill.id,
        method="online",
        provider=provider.name,
        status="pending",
        amount=amount,
        tip=tip,
    )
    session.add(payment)
    await session.flush()
    checkout = await provider.create_checkout(payment.id, amount + tip)
    payment.provider_ref = checkout.provider_ref
    return payment, checkout.checkout_url


async def settle_online(
    session: AsyncSession, payment: Payment, ok: bool, error: str | None = None
) -> None:
    """Apply a gateway result. Repeated webhooks for the same payment change nothing."""
    if payment.status != "pending":
        return
    bill = await get_bill(session, payment.outlet_id, payment.bill_id, lock=True)
    if not ok:
        payment.status, payment.note = "failed", error
        await notify_guest(session, bill, "payment.failed")
        return
    if bill.status != "issued" or payment.amount > balance(bill):
        payment.status, payment.note = "failed", "Bill changed before payment arrived"
        await hooks.fire("payment.orphaned", session, payment=payment)
        return
    payment.status, payment.completed_at = "success", utcnow()
    await apply_success(session, bill, payment)


async def payment_by_ref(session: AsyncSession, provider: str, ref: str) -> Payment:
    payment = await session.scalar(
        select(Payment).where(Payment.provider == provider, Payment.provider_ref == ref)
    )
    if payment is None:
        raise NotFound("Unknown payment reference")
    return payment


async def refund_payment(
    session: AsyncSession,
    bill: Bill,
    payment: Payment,
    amount: int,
    reason: str,
    actor: uuid.UUID,
) -> Refund:
    if payment.status != "success" or payment.bill_id != bill.id:
        raise Conflict("Only a completed payment can be refunded")
    if amount > payment.amount - payment.refunded:
        raise Unprocessable("That is more than what is left to refund on this payment")
    ref = await get_provider(payment.provider).refund(payment.provider_ref, amount)
    row = Refund(
        outlet_id=bill.outlet_id,
        payment_id=payment.id,
        amount=amount,
        reason=reason,
        provider_ref=ref,
        created_by=actor,
    )
    session.add(row)
    payment.refunded += amount
    bill.paid -= amount
    if bill.status == "paid" and bill.paid < bill.total:
        bill.status, bill.paid_at = "issued", None
    await emit(
        session,
        bill.outlet_id,
        billing_channel(bill.outlet_id),
        "payment.refunded",
        {**bill_event(bill), "payment_id": str(payment.id), "amount": amount},
    )
    await hooks.fire("payment.refunded", session, bill=bill, payment=payment, refund=row)
    return row


# ---- void --------------------------------------------------------------------------------------


async def void_bill(session: AsyncSession, bill: Bill, reason: str) -> CreditNote | None:
    """Cancel an issued invoice with a credit note. Payments must be refunded first."""
    if bill.status not in {"issued", "paid"}:
        raise Conflict("Only an issued bill can be voided")
    if bill.paid > 0:
        raise Conflict("Refund the payments on this bill before voiding it")
    outlet = await session.get(Outlet, bill.outlet_id)
    assert outlet is not None
    fy = financial_year(business_date(outlet.timezone))
    seq = await next_number(session, bill.outlet_id, f"credit_note:{fy}")
    note = CreditNote(
        outlet_id=bill.outlet_id,
        bill_id=bill.id,
        number=f"CN/{fy}/{seq:05d}",
        amount=bill.total,
        taxable=bill.taxable,
        cgst=bill.cgst,
        sgst=bill.sgst,
        reason=reason,
    )
    session.add(note)
    bill.status, bill.voided_at, bill.void_reason = "void", utcnow(), reason
    await orders.release_billed_orders(session, bill.session_id)
    sitting = await session.get(SeatingSession, bill.session_id)
    if sitting and sitting.status == "closed":
        # If the table already has a new party the voided visit simply stays closed.
        with contextlib.suppress(Conflict):
            await floor.reopen_session(session, bill.outlet_id, sitting)
    await emit(
        session, bill.outlet_id, billing_channel(bill.outlet_id), "bill.voided", bill_event(bill)
    )
    await notify_guest(session, bill, "bill.updated")
    await hooks.fire("bill.voided", session, bill=bill, credit_note=note)
    return note


# ---- splitting ---------------------------------------------------------------------------------


async def split_by_items(
    session: AsyncSession, bill: Bill, groups: list[list[uuid.UUID]]
) -> s.SplitOut:
    """What each group owes if it pays for its own dishes. Unassigned dishes are shared."""
    items, _, _ = await load_parts(session, bill)
    value = {i.id: i.taxable + i.cgst + i.sgst for i in items if not i.voided}
    seen: set[uuid.UUID] = set()
    weights: list[int] = []
    for group in groups:
        for item_id in group:
            if item_id not in value or item_id in seen:
                raise Unprocessable("Each dish can be in one group only, and must be on the bill")
            seen.add(item_id)
        weights.append(sum(value[i] for i in group))
    shared = sum(v for k, v in value.items() if k not in seen)
    shares = calc.allocate(bill.total, [*weights, shared])
    # The shared dishes are split equally over the groups.
    extra = calc.equal_parts(shares[-1], len(groups))
    return s.SplitOut(
        amounts=[a + b for a, b in zip(shares[:-1], extra, strict=True)], shared=shares[-1]
    )


# ---- output ------------------------------------------------------------------------------------


async def bill_out(session: AsyncSession, bill: Bill) -> s.BillOut:
    items, discounts, payments = await load_parts(session, bill)
    return s.BillOut(
        id=bill.id,
        session_id=bill.session_id,
        table_number=await table_number(session, bill),
        status=bill.status,
        invoice_number=bill.invoice_number,
        customer_id=bill.customer_id,
        net=bill.net,
        discount=bill.discount,
        service_charge=bill.service_charge,
        taxable=bill.taxable,
        cgst=bill.cgst,
        sgst=bill.sgst,
        round_off=bill.round_off,
        total=bill.total,
        paid=bill.paid,
        balance=balance(bill) if bill.status in {"issued", "open"} else 0,
        tips=bill.tips,
        created_at=bill.created_at,
        issued_at=bill.issued_at,
        paid_at=bill.paid_at,
        void_reason=bill.void_reason,
        items=[s.BillItemOut.model_validate(i) for i in items],
        discounts=[s.DiscountOut.model_validate(d) for d in discounts],
        payments=[s.PaymentOut.model_validate(p) for p in payments if p.status != "failed"],
    )


# ---- day close ---------------------------------------------------------------------------------


async def day_summary(
    session: AsyncSession, outlet_id: uuid.UUID, day: date | None = None
) -> s.DaySummary:
    outlet = await session.get(Outlet, outlet_id)
    assert outlet is not None
    the_day = day or business_date(outlet.timezone)
    start, end = business_day_bounds(outlet.timezone, the_day)
    bills = (
        await session.execute(
            select(
                func.count(),
                func.coalesce(func.sum(Bill.total), 0),
                func.coalesce(func.sum(Bill.discount), 0),
                func.coalesce(func.sum(Bill.service_charge), 0),
                func.coalesce(func.sum(Bill.taxable), 0),
                func.coalesce(func.sum(Bill.cgst), 0),
                func.coalesce(func.sum(Bill.sgst), 0),
                func.coalesce(func.sum(Bill.round_off), 0),
            ).where(
                Bill.outlet_id == outlet_id,
                Bill.status == "paid",
                Bill.paid_at >= start,
                Bill.paid_at < end,
            )
        )
    ).one()
    by_method: dict[str, int] = defaultdict(int)
    tips = 0
    for method, amount, tip in (
        await session.execute(
            select(Payment.method, Payment.amount, Payment.tip).where(
                Payment.outlet_id == outlet_id,
                Payment.status == "success",
                Payment.completed_at >= start,
                Payment.completed_at < end,
            )
        )
    ).all():
        by_method[method] += amount + tip
        tips += tip
    refunds = (
        await session.execute(
            select(Payment.method, Refund.amount)
            .join(Payment, Payment.id == Refund.payment_id)
            .where(
                Refund.outlet_id == outlet_id, Refund.created_at >= start, Refund.created_at < end
            )
        )
    ).all()
    refunded = sum(a for _, a in refunds)
    cash_refunds = sum(a for m, a in refunds if m == "cash")
    unsettled = await session.scalar(
        select(func.count())
        .select_from(Bill)
        .where(Bill.outlet_id == outlet_id, Bill.status.in_(["open", "issued"]), Bill.total > 0)
    )
    open_sessions = await session.scalar(
        select(func.count())
        .select_from(SeatingSession)
        .where(SeatingSession.outlet_id == outlet_id, SeatingSession.status == "open")
    )
    closed = await session.scalar(
        select(DayClose).where(DayClose.outlet_id == outlet_id, DayClose.day == the_day)
    )
    cash_in = sum(
        await hooks.collect("day.cash_in", session, outlet_id=outlet_id, start=start, end=end)
    )
    return s.DaySummary(
        day=the_day,
        bills_paid=bills[0],
        gross=bills[1],
        discount=bills[2],
        service_charge=bills[3],
        taxable=bills[4],
        cgst=bills[5],
        sgst=bills[6],
        round_off=bills[7],
        by_method=dict(by_method),
        refunds=refunded,
        tips=tips,
        expected_cash=by_method.get("cash", 0) - cash_refunds + cash_in,
        unsettled_bills=unsettled or 0,
        open_sessions=open_sessions or 0,
        closed=closed is not None,
        counted_cash=closed.counted_cash if closed else None,
        variance=(closed.counted_cash - closed.expected_cash) if closed else None,
    )


async def close_day(
    session: AsyncSession, outlet_id: uuid.UUID, data: s.DayCloseIn, actor: uuid.UUID
) -> s.DaySummary:
    summary = await day_summary(session, outlet_id)
    if summary.closed:
        raise Conflict("This business day is already closed")
    if (summary.unsettled_bills or summary.open_sessions) and not data.force:
        raise Conflict(
            f"{summary.open_sessions} tables are open and {summary.unsettled_bills} bills "
            "are unpaid. Settle them or close with force."
        )
    session.add(
        DayClose(
            outlet_id=outlet_id,
            day=summary.day,
            summary=summary.model_dump(mode="json"),
            expected_cash=summary.expected_cash,
            counted_cash=data.counted_cash,
            note=data.note,
            closed_by=actor,
        )
    )
    await session.flush()
    await hooks.fire("day.closed", session, outlet_id=outlet_id, day=summary.day)
    return await day_summary(session, outlet_id, summary.day)


# ---- guards on other modules -------------------------------------------------------------------


@hooks.on("order.placing")
async def block_orders_after_invoice(session: AsyncSession, *, session_row: SeatingSession) -> None:
    bill = await live_bill(session, session_row.id)
    if bill and bill.status != "open":
        raise Conflict("The bill has been issued for this table. Please ask your waiter.")


@hooks.on("session.closing")
async def block_close_when_unsettled(session: AsyncSession, *, session_row: SeatingSession) -> None:
    bill = await live_bill(session, session_row.id)
    if bill and bill.status in {"issued"} and bill.total > 0:
        raise Conflict("This table has an unpaid bill")
    if bill is None or bill.status == "open":
        live = await session.scalar(
            select(func.count())
            .select_from(OrderItem)
            .where(
                OrderItem.order_id.in_(orders_of(session_row.id)), OrderItem.status != "cancelled"
            )
        )
        if live:
            raise Conflict("This table has orders that are not billed")
