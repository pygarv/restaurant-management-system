"""Customer API for staff, billing helpers, and the guest's own loyalty flow."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from app.billing import schemas as bs
from app.billing import service as billing
from app.core import flags
from app.core.audit import audit
from app.core.auth import Guest, require
from app.core.errors import Conflict, Forbidden, NotFound
from app.core.phone import mask_phone
from app.core.principals import GuestPrincipal, StaffPrincipal
from app.core.ratelimit import limit
from app.core.security import decrypt
from app.customers import schemas as s
from app.customers import service
from app.customers.models import ConsentEvent, Customer, PointsLedger, WalletLedger
from app.db import SessionDep
from app.floor.models import SeatingSession

router = APIRouter(tags=["customers"])
guest = APIRouter(prefix="/guest", tags=["guest"])

Reader = Annotated[StaffPrincipal, Depends(require("customers.read"))]
Writer = Annotated[StaffPrincipal, Depends(require("customers.write"))]
Biller = Annotated[StaffPrincipal, Depends(require("billing.write"))]


def _full(p: StaffPrincipal) -> bool:
    return p.can("customers.view_phone")


# ---- customers ---------------------------------------------------------------------------------


@router.get("/customers")
async def list_customers(
    session: SessionDep,
    p: Reader,
    q: str | None = None,
    limit_: Annotated[int, Query(alias="limit", ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, object]:
    rows, total = await service.search(session, p.outlet_id, q, limit_, offset)
    items = [await service.customer_out(session, r, full_phone=_full(p)) for r in rows]
    return {"items": items, "total": total}


@router.get("/customers/lookup")
async def lookup(session: SessionDep, p: Reader, phone: str) -> s.CustomerOut:
    row = await service.find_by_phone(session, p.outlet_id, phone)
    if row is None or row.erased:
        raise NotFound("No customer with this number")
    return await service.customer_out(session, row, full_phone=_full(p))


@router.post("/customers", status_code=201)
async def create_customer(data: s.CustomerIn, session: SessionDep, p: Writer) -> s.CustomerOut:
    row = await service.upsert_customer(
        session,
        p.outlet_id,
        data.phone,
        name=data.name,
        opt_in=True if data.whatsapp_opt_in else None,
    )
    return await service.customer_out(session, row, full_phone=_full(p))


@router.get("/customers/{customer_id}")
async def get_customer(customer_id: uuid.UUID, session: SessionDep, p: Reader) -> s.CustomerDetail:
    row = await service.get_customer(session, p.outlet_id, customer_id)
    base = await service.customer_out(session, row, full_phone=_full(p))
    points = await session.scalars(
        select(PointsLedger)
        .where(PointsLedger.customer_id == row.id)
        .order_by(PointsLedger.id.desc())
        .limit(30)
    )
    wallet = await session.scalars(
        select(WalletLedger)
        .where(WalletLedger.customer_id == row.id)
        .order_by(WalletLedger.id.desc())
        .limit(30)
    )
    consent = await session.scalars(
        select(ConsentEvent)
        .where(ConsentEvent.customer_id == row.id)
        .order_by(ConsentEvent.id.desc())
        .limit(20)
    )
    return s.CustomerDetail(
        **base.model_dump(),
        points_ledger=[_ledger(r) for r in points],
        wallet_ledger=[_ledger(r) for r in wallet],
        consent=[
            s.ConsentRow(granted=c.granted, source=c.source, created_at=c.created_at)
            for c in consent
        ],
    )


def _ledger(r: PointsLedger | WalletLedger) -> s.LedgerRow:
    return s.LedgerRow(
        id=r.id,
        delta=r.delta,
        balance_after=r.balance_after,
        reason=r.reason,
        note=r.note,
        created_at=r.created_at,
    )


@router.patch("/customers/{customer_id}")
async def update_customer(
    customer_id: uuid.UUID, data: s.CustomerPatch, session: SessionDep, p: Writer
) -> s.CustomerOut:
    row = await service.get_customer(session, p.outlet_id, customer_id)
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(row, key, value)
    return await service.customer_out(session, row, full_phone=_full(p))


@router.post("/customers/{customer_id}/consent")
async def set_consent(
    customer_id: uuid.UUID, data: s.ConsentIn, session: SessionDep, p: Writer
) -> s.CustomerOut:
    row = await service.get_customer(session, p.outlet_id, customer_id)
    if row.whatsapp_opt_in != data.granted:
        await service.set_consent(session, row, data.granted, data.source)
    return await service.customer_out(session, row, full_phone=_full(p))


@router.post("/customers/merge")
async def merge(data: s.MergeIn, session: SessionDep, p: Writer) -> s.CustomerOut:
    target = await service.merge(session, p.outlet_id, data.source_id, data.target_id)
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="customer.merge",
        entity="customer",
        entity_id=target.id,
        data={"source": str(data.source_id)},
    )
    return await service.customer_out(session, target, full_phone=_full(p))


@router.delete("/customers/{customer_id}", status_code=204)
async def erase_customer(customer_id: uuid.UUID, session: SessionDep, p: Writer) -> None:
    row = await service.get_customer(session, p.outlet_id, customer_id)
    await service.erase(session, row)
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="customer.erase",
        entity="customer",
        entity_id=row.id,
    )


@router.post("/customers/{customer_id}/points")
async def adjust_points(
    customer_id: uuid.UUID, data: s.PointsAdjustIn, session: SessionDep, p: Writer
) -> s.CustomerOut:
    row = await service.get_customer(session, p.outlet_id, customer_id, lock=True)
    await service.add_points(session, row, data.delta, "adjust", note=data.reason)
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="points.adjust",
        entity="customer",
        entity_id=row.id,
        data={"delta": data.delta, "reason": data.reason},
    )
    return await service.customer_out(session, row, full_phone=_full(p))


@router.post("/customers/{customer_id}/wallet/topup")
async def wallet_topup(
    customer_id: uuid.UUID, data: s.WalletTopupIn, session: SessionDep, p: Writer
) -> s.CustomerOut:
    row = await service.get_customer(session, p.outlet_id, customer_id, lock=True)
    await service.topup(session, row, data.amount, data.method, p.user_id)
    return await service.customer_out(session, row, full_phone=_full(p))


@router.post("/customers/{customer_id}/wallet/adjust")
async def wallet_adjust(
    customer_id: uuid.UUID, data: s.WalletAdjustIn, session: SessionDep, p: Writer
) -> s.CustomerOut:
    row = await service.get_customer(session, p.outlet_id, customer_id, lock=True)
    await service.add_wallet(session, row, data.delta, "adjust", note=data.reason, by=p.user_id)
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="wallet.adjust",
        entity="customer",
        entity_id=row.id,
        data={"delta": data.delta, "reason": data.reason},
    )
    return await service.customer_out(session, row, full_phone=_full(p))


# ---- at the bill, for staff --------------------------------------------------------------------


async def _bill(session: SessionDep, p: StaffPrincipal, bill_id: uuid.UUID) -> tuple:  # type: ignore[type-arg]
    bill = await billing.get_bill(session, p.outlet_id, bill_id, lock=True)
    sitting = await session.get(SeatingSession, bill.session_id)
    assert sitting is not None
    return bill, sitting


@router.put("/bills/{bill_id}/customer")
async def set_bill_customer(
    bill_id: uuid.UUID, data: s.BillCustomerIn, session: SessionDep, p: Biller
) -> bs.BillOut:
    """Attach the customer's phone to the bill."""
    bill, sitting = await _bill(session, p, bill_id)
    customer = await service.upsert_customer(
        session,
        p.outlet_id,
        data.phone,
        name=data.name,
        opt_in=True if data.whatsapp_opt_in else None,
    )
    await service.attach_to_bill(session, bill, sitting, customer)
    return await billing.bill_out(session, bill)


async def _bill_customer(session: SessionDep, bill_id: uuid.UUID, p: StaffPrincipal):  # type: ignore[no-untyped-def]
    bill, _ = await _bill(session, p, bill_id)
    if not bill.customer_id:
        raise Conflict("Add the customer's phone to the bill first")
    customer = await service.get_customer(session, p.outlet_id, bill.customer_id, lock=True)
    return bill, customer


@router.post("/bills/{bill_id}/redeem-points")
async def redeem_points(
    bill_id: uuid.UUID, data: s.RedeemIn, session: SessionDep, p: Biller
) -> bs.BillOut:
    bill, customer = await _bill_customer(session, bill_id, p)
    await service.redeem_points(session, bill, customer, data.points)
    return await billing.bill_out(session, bill)


@router.post("/bills/{bill_id}/pay-wallet", status_code=201)
async def pay_wallet(
    bill_id: uuid.UUID, data: s.WalletPayIn, session: SessionDep, p: Biller
) -> bs.BillOut:
    bill, customer = await _bill_customer(session, bill_id, p)
    await service.pay_from_wallet(session, bill, customer, data.amount)
    return await billing.bill_out(session, bill)


# ---- guest -------------------------------------------------------------------------------------


async def _sitting(session: SessionDep, g: GuestPrincipal) -> SeatingSession:
    row = await session.get(SeatingSession, g.session_id)
    if row is None:
        raise NotFound("Session not found")
    return row


async def _guest_customer(session: SessionDep, sitting: SeatingSession) -> Customer:
    if sitting.customer_id is None:
        raise Conflict("Please enter your phone number first")
    return await service.get_customer(session, sitting.outlet_id, sitting.customer_id, lock=True)


async def _guest_view(
    session: SessionDep, sitting: SeatingSession, customer: Customer
) -> s.GuestCustomerOut:
    phone = mask_phone(decrypt(customer.phone_enc))
    if not await service.is_verified(session, sitting.id, customer.id):
        return s.GuestCustomerOut(phone=phone, verified=False)
    detail = await service.customer_out(session, customer, full_phone=False)
    rate = int(await flags.get_setting(session, customer.outlet_id, "loyalty.paise_per_point"))
    return s.GuestCustomerOut(
        phone=phone,
        verified=True,
        name=customer.name,
        points=customer.points,
        wallet=customer.wallet,
        tier=detail.tier,
        points_value=customer.points * rate,
    )


@guest.put("/bill/customer", dependencies=[Depends(limit("guest-phone", 10, 600))])
async def guest_set_phone(
    data: s.BillCustomerIn, session: SessionDep, g: Guest
) -> s.GuestCustomerOut:
    """Phone is asked at billing. Consent is recorded only when the guest ticks the box."""
    sitting = await _sitting(session, g)
    bill = await billing.bill_for_session(session, sitting.outlet_id, sitting)
    customer = await service.upsert_customer(
        session,
        sitting.outlet_id,
        data.phone,
        name=data.name,
        opt_in=True if data.whatsapp_opt_in else None,
        source="guest_bill",
    )
    await service.attach_to_bill(session, bill, sitting, customer)
    return await _guest_view(session, sitting, customer)


@guest.get("/customer")
async def guest_customer(session: SessionDep, g: Guest) -> s.GuestCustomerOut:
    sitting = await _sitting(session, g)
    return await _guest_view(session, sitting, await _guest_customer(session, sitting))


@guest.post("/customer/otp", dependencies=[Depends(limit("guest-otp", 5, 600))])
async def guest_send_otp(session: SessionDep, g: Guest) -> s.OtpOut:
    sitting = await _sitting(session, g)
    customer = await _guest_customer(session, sitting)
    code = await service.request_otp(session, sitting, customer)
    return s.OtpOut(sent=True, dev_code=code)


@guest.post("/customer/verify", dependencies=[Depends(limit("guest-verify", 20, 600))])
async def guest_verify(data: s.VerifyIn, session: SessionDep, g: Guest) -> s.GuestCustomerOut:
    sitting = await _sitting(session, g)
    customer = await _guest_customer(session, sitting)
    await service.verify_otp(session, sitting, customer, data.code)
    return await _guest_view(session, sitting, customer)


async def _verified_bill(session: SessionDep, g: GuestPrincipal):  # type: ignore[no-untyped-def]
    sitting = await _sitting(session, g)
    customer = await _guest_customer(session, sitting)
    if not await service.is_verified(session, sitting.id, customer.id):
        raise Forbidden("Verify your phone number first", code="phone_not_verified")
    bill = await billing.bill_for_session(session, sitting.outlet_id, sitting)
    bill = await billing.get_bill(session, bill.outlet_id, bill.id, lock=True)
    return bill, customer


@guest.post("/bill/redeem-points")
async def guest_redeem(data: s.RedeemIn, session: SessionDep, g: Guest) -> bs.BillOut:
    bill, customer = await _verified_bill(session, g)
    if bill.status != "open":
        raise Conflict("Points can only be used before the bill is finalised. Ask your waiter.")
    await service.redeem_points(session, bill, customer, data.points)
    return await billing.bill_out(session, bill)


@guest.post("/bill/pay-wallet", status_code=201)
async def guest_pay_wallet(data: s.WalletPayIn, session: SessionDep, g: Guest) -> bs.BillOut:
    bill, customer = await _verified_bill(session, g)
    await service.pay_from_wallet(session, bill, customer, data.amount)
    return await billing.bill_out(session, bill)
