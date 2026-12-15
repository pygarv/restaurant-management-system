"""Billing API for staff, the payment webhook and the guest's own bill."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import select

from app.billing import calc, invoice, service
from app.billing import schemas as s
from app.billing.models import Bill, DayClose, Payment
from app.billing.providers import SandboxProvider, get_provider
from app.config import get_settings
from app.core.audit import audit
from app.core.auth import Guest, require
from app.core.errors import Conflict, NotFound
from app.core.principals import GuestPrincipal, StaffPrincipal
from app.core.ratelimit import limit
from app.db import SessionDep
from app.floor.models import SeatingSession

router = APIRouter(tags=["billing"])
guest = APIRouter(prefix="/guest", tags=["guest"])

Reader = Annotated[StaffPrincipal, Depends(require("billing.read"))]
Writer = Annotated[StaffPrincipal, Depends(require("billing.write"))]
Discounter = Annotated[StaffPrincipal, Depends(require("billing.discount"))]
Refunder = Annotated[StaffPrincipal, Depends(require("billing.refund"))]
Voider = Annotated[StaffPrincipal, Depends(require("billing.void"))]
DayCloser = Annotated[StaffPrincipal, Depends(require("billing.dayclose"))]


async def _open_bill(session: SessionDep, p: StaffPrincipal, bill_id: uuid.UUID) -> Bill:
    return await service.get_bill(session, p.outlet_id, bill_id, lock=True)


# ---- bills -------------------------------------------------------------------------------------


@router.get("/bills")
async def list_bills(
    session: SessionDep,
    p: Reader,
    status: str | None = None,
    limit_: Annotated[int, Query(alias="limit", ge=1, le=200)] = 50,
) -> list[s.BillRow]:
    q = select(Bill).where(Bill.outlet_id == p.outlet_id)
    if status:
        q = q.where(Bill.status == status)
    rows = (await session.scalars(q.order_by(Bill.created_at.desc()).limit(limit_))).all()
    out = []
    for b in rows:
        out.append(
            s.BillRow(
                id=b.id,
                status=b.status,
                invoice_number=b.invoice_number,
                table_number=await service.table_number(session, b),
                total=b.total,
                paid=b.paid,
                created_at=b.created_at,
            )
        )
    return out


@router.post("/sessions/{session_id}/bill")
async def bill_for_session(session_id: uuid.UUID, session: SessionDep, p: Writer) -> s.BillOut:
    """Open the bill for a table, or return the one that exists, refreshed from its orders."""
    sitting = await session.get(SeatingSession, session_id)
    if sitting is None or sitting.outlet_id != p.outlet_id:
        raise NotFound("Session not found")
    if sitting.status != "open" and await service.live_bill(session, sitting.id) is None:
        raise Conflict("This visit is closed and has no bill")
    bill = await service.bill_for_session(session, p.outlet_id, sitting)
    return await service.bill_out(session, bill)


@router.get("/bills/{bill_id}")
async def get_bill(bill_id: uuid.UUID, session: SessionDep, p: Reader) -> s.BillOut:
    return await service.bill_out(session, await service.get_bill(session, p.outlet_id, bill_id))


@router.post("/bills/{bill_id}/items/{item_id}/void")
async def void_item(
    bill_id: uuid.UUID, item_id: uuid.UUID, data: s.VoidIn, session: SessionDep, p: Voider
) -> s.BillOut:
    bill = await _open_bill(session, p, bill_id)
    await service.void_line(session, bill, item_id, data.reason)
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="bill.void_item",
        entity="bill",
        entity_id=bill.id,
        data={"item": str(item_id), "reason": data.reason},
    )
    return await service.bill_out(session, bill)


@router.post("/bills/{bill_id}/discounts", status_code=201)
async def add_discount(
    bill_id: uuid.UUID, data: s.DiscountIn, session: SessionDep, p: Discounter
) -> s.BillOut:
    bill = await _open_bill(session, p, bill_id)
    row = await service.add_discount(
        session, bill, mode=data.mode, value=data.value, reason=data.reason, created_by=p.user_id
    )
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="bill.discount",
        entity="bill",
        entity_id=bill.id,
        data={"mode": row.mode, "value": row.value, "reason": row.reason},
    )
    return await service.bill_out(session, bill)


@router.delete("/bills/{bill_id}/discounts/{discount_id}")
async def remove_discount(
    bill_id: uuid.UUID, discount_id: uuid.UUID, session: SessionDep, p: Discounter
) -> s.BillOut:
    bill = await _open_bill(session, p, bill_id)
    await service.remove_discount(session, bill, discount_id)
    return await service.bill_out(session, bill)


@router.post("/bills/{bill_id}/issue")
async def issue_bill(bill_id: uuid.UUID, session: SessionDep, p: Writer) -> s.BillOut:
    bill = await _open_bill(session, p, bill_id)
    await service.issue(session, bill)
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="bill.issue",
        entity="bill",
        entity_id=bill.id,
        data={"invoice": bill.invoice_number, "total": bill.total},
    )
    return await service.bill_out(session, bill)


@router.post("/bills/{bill_id}/void")
async def void_bill(
    bill_id: uuid.UUID, data: s.VoidIn, session: SessionDep, p: Voider
) -> s.BillOut:
    bill = await _open_bill(session, p, bill_id)
    await service.void_bill(session, bill, data.reason)
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="bill.void",
        entity="bill",
        entity_id=bill.id,
        data={"invoice": bill.invoice_number, "reason": data.reason},
    )
    return await service.bill_out(session, bill)


@router.post("/bills/{bill_id}/payments", status_code=201)
async def add_payment(
    bill_id: uuid.UUID, data: s.PaymentIn, session: SessionDep, p: Writer
) -> s.BillOut:
    bill = await _open_bill(session, p, bill_id)
    await service.record_payment(
        session,
        bill,
        method=data.method,
        amount=data.amount,
        tip=data.tip,
        reference=data.reference,
        created_by=p.user_id,
    )
    return await service.bill_out(session, bill)


@router.post("/bills/{bill_id}/payments/{payment_id}/refund")
async def refund(
    bill_id: uuid.UUID, payment_id: uuid.UUID, data: s.RefundIn, session: SessionDep, p: Refunder
) -> s.BillOut:
    bill = await _open_bill(session, p, bill_id)
    payment = await session.get(Payment, payment_id)
    if payment is None or payment.bill_id != bill.id:
        raise NotFound("Payment not found")
    await service.refund_payment(session, bill, payment, data.amount, data.reason, p.user_id)
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="payment.refund",
        entity="payment",
        entity_id=payment.id,
        data={"amount": data.amount, "reason": data.reason},
    )
    return await service.bill_out(session, bill)


@router.get("/bills/{bill_id}/equal-split")
async def equal_split(
    bill_id: uuid.UUID, session: SessionDep, p: Reader, parts: Annotated[int, Query(ge=2, le=20)]
) -> s.EqualSplitOut:
    bill = await service.get_bill(session, p.outlet_id, bill_id)
    return s.EqualSplitOut(amounts=calc.equal_parts(service.balance(bill), parts))


@router.post("/bills/{bill_id}/split")
async def split(bill_id: uuid.UUID, data: s.SplitIn, session: SessionDep, p: Reader) -> s.SplitOut:
    bill = await service.get_bill(session, p.outlet_id, bill_id)
    return await service.split_by_items(session, bill, data.groups)


@router.get("/bills/{bill_id}/invoice.pdf")
async def invoice_pdf(bill_id: uuid.UUID, session: SessionDep, p: Reader) -> Response:
    bill = await service.get_bill(session, p.outlet_id, bill_id)
    if bill.invoice_number is None:
        raise Conflict("The invoice has not been issued yet")
    items, _, _ = await service.load_parts(session, bill)
    pdf = invoice.render_invoice(
        bill, [i for i in items if not i.voided], await service.table_number(session, bill)
    )
    name = (bill.invoice_number or "invoice").replace("/", "-")
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{name}.pdf"'},
    )


@router.post("/bills/{bill_id}/print", status_code=201)
async def print_bill(bill_id: uuid.UUID, session: SessionDep, p: Writer) -> dict[str, str]:
    bill = await service.get_bill(session, p.outlet_id, bill_id)
    if bill.invoice_number is None:
        raise Conflict("The invoice has not been issued yet")
    job = await service.print_bill(session, bill)
    return {"job_id": str(job.id)}


# ---- day close ---------------------------------------------------------------------------------


@router.get("/billing/day-summary")
async def day_summary(session: SessionDep, p: DayCloser, day: date | None = None) -> s.DaySummary:
    return await service.day_summary(session, p.outlet_id, day)


@router.post("/billing/day-close")
async def close_day(data: s.DayCloseIn, session: SessionDep, p: DayCloser) -> s.DaySummary:
    result = await service.close_day(session, p.outlet_id, data, p.user_id)
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="day.close",
        entity="day_close",
        entity_id=str(result.day),
        data={"counted": data.counted_cash, "forced": data.force},
    )
    return result


@router.get("/billing/day-closes")
async def day_closes(session: SessionDep, p: DayCloser) -> list[dict[str, object]]:
    rows = await session.scalars(
        select(DayClose)
        .where(DayClose.outlet_id == p.outlet_id)
        .order_by(DayClose.day.desc())
        .limit(60)
    )
    return [
        {
            "day": r.day.isoformat(),
            "expected_cash": r.expected_cash,
            "counted_cash": r.counted_cash,
            "variance": r.counted_cash - r.expected_cash,
            "note": r.note,
        }
        for r in rows
    ]


# ---- payment webhook ---------------------------------------------------------------------------


@router.post("/payments/webhook/{provider}")
async def webhook(provider: str, request: Request, session: SessionDep) -> dict[str, bool]:
    """Gateway callback. The provider checks the signature; repeats are harmless."""
    body = await request.body()
    event = get_provider(provider).parse_webhook(dict(request.headers), body)
    payment = await service.payment_by_ref(session, provider, event.provider_ref)
    await service.settle_online(session, payment, event.ok, event.error)
    return {"ok": True}


# ---- guest -------------------------------------------------------------------------------------


async def _guest_bill(session: SessionDep, g: GuestPrincipal) -> Bill:
    sitting = await session.get(SeatingSession, g.session_id)
    if sitting is None:
        raise NotFound("Session not found")
    bill = await service.bill_for_session(session, sitting.outlet_id, sitting)
    return await service.get_bill(session, bill.outlet_id, bill.id, lock=True)


@guest.get("/bill")
async def my_bill(session: SessionDep, g: Guest) -> s.BillOut:
    return await service.bill_out(session, await _guest_bill(session, g))


@guest.post("/bill/pay", dependencies=[Depends(limit("guest-pay", 10, 60))])
async def pay_online(data: s.OnlinePayIn, session: SessionDep, g: Guest) -> s.OnlinePayOut:
    bill = await _guest_bill(session, g)
    payment, url = await service.start_online_payment(session, bill, data.amount, data.tip)
    return s.OnlinePayOut(
        payment_id=payment.id,
        provider=payment.provider,
        checkout_url=url,
        amount=payment.amount,
        tip=payment.tip,
    )


@guest.get("/payments/{payment_id}")
async def payment_status(payment_id: uuid.UUID, session: SessionDep, g: Guest) -> s.PaymentOut:
    payment = await session.get(Payment, payment_id)
    bill = await session.get(Bill, payment.bill_id) if payment else None
    if payment is None or bill is None or bill.session_id != g.session_id:
        raise NotFound("Payment not found")
    return s.PaymentOut.model_validate(payment)


@guest.post("/payments/{payment_id}/sandbox-pay")
async def sandbox_pay(payment_id: uuid.UUID, session: SessionDep, g: Guest) -> s.PaymentOut:
    """Complete a sandbox payment from the demo checkout page. Never available in production."""
    payment = await session.get(Payment, payment_id)
    bill = await session.get(Bill, payment.bill_id) if payment else None
    sandbox = isinstance(get_provider("sandbox"), SandboxProvider)
    if (
        payment is None
        or bill is None
        or bill.session_id != g.session_id
        or payment.provider != "sandbox"
        or not sandbox
        or get_settings().env == "prod"
    ):
        raise NotFound("Payment not found")
    await service.settle_online(session, payment, True)
    return s.PaymentOut.model_validate(payment)
