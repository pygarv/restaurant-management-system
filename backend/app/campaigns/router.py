"""Campaign, segment, offer and journey API."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from app.billing import schemas as bs
from app.billing import service as billing
from app.campaigns import offers, planner, segments, service
from app.campaigns import schemas as s
from app.campaigns.models import Campaign, Journey, Offer, OfferRedemption, Segment
from app.core.audit import audit
from app.core.auth import Guest, require
from app.core.errors import Conflict, NotFound
from app.core.models import Outlet
from app.core.principals import StaffPrincipal
from app.core.ratelimit import limit
from app.db import SessionDep
from app.floor.models import SeatingSession

router = APIRouter(tags=["campaigns"])
guest = APIRouter(prefix="/guest", tags=["guest"])

Reader = Annotated[StaffPrincipal, Depends(require("campaigns.read"))]
Writer = Annotated[StaffPrincipal, Depends(require("campaigns.write"))]
Approver = Annotated[StaffPrincipal, Depends(require("campaigns.approve"))]
Biller = Annotated[StaffPrincipal, Depends(require("billing.write"))]


def _dump(rules: list[s.RuleIn]) -> list[dict[str, object]]:
    return [r.model_dump() for r in rules]


def _campaign_out(row: Campaign, stats: dict[str, int] | None = None) -> s.CampaignOut:
    out = s.CampaignOut.model_validate(row, from_attributes=True)
    out.stats = stats
    return out


# ---- segments ----------------------------------------------------------------------------------


@router.post("/segments/preview")
async def preview(data: s.PreviewIn, session: SessionDep, p: Reader) -> dict[str, int]:
    return {"size": await segments.count_audience(session, p.outlet_id, _dump(data.rules))}


@router.get("/segments")
async def list_segments(session: SessionDep, p: Reader) -> list[s.SegmentOut]:
    rows = await session.scalars(
        select(Segment).where(Segment.outlet_id == p.outlet_id).order_by(Segment.name)
    )
    return [
        s.SegmentOut(
            id=r.id,
            name=r.name,
            rules=r.rules,
            size=await segments.count_audience(session, p.outlet_id, r.rules),
        )
        for r in rows
    ]


@router.post("/segments", status_code=201)
async def create_segment(data: s.SegmentIn, session: SessionDep, p: Writer) -> s.SegmentOut:
    rules = [r.model_dump() for r in segments.check_rules(_dump(data.rules))]
    row = Segment(outlet_id=p.outlet_id, name=data.name, rules=rules)
    session.add(row)
    await session.flush()
    return s.SegmentOut(
        id=row.id,
        name=row.name,
        rules=rules,
        size=await segments.count_audience(session, p.outlet_id, rules),
    )


@router.delete("/segments/{segment_id}", status_code=204)
async def delete_segment(segment_id: uuid.UUID, session: SessionDep, p: Writer) -> None:
    row = await session.get(Segment, segment_id)
    if row is None or row.outlet_id != p.outlet_id:
        raise NotFound("Segment not found")
    await session.delete(row)


# ---- offers ------------------------------------------------------------------------------------


async def _offer_out(session: SessionDep, row: Offer) -> s.OfferOut:
    used = await session.scalar(
        select(func.count()).select_from(OfferRedemption).where(OfferRedemption.offer_id == row.id)
    )
    return s.OfferOut.model_validate(row, from_attributes=True).model_copy(
        update={"redeemed": int(used or 0)}
    )


@router.get("/offers")
async def list_offers(session: SessionDep, p: Reader) -> list[s.OfferOut]:
    rows = await session.scalars(
        select(Offer).where(Offer.outlet_id == p.outlet_id).order_by(Offer.created_at.desc())
    )
    return [await _offer_out(session, r) for r in rows]


@router.post("/offers", status_code=201)
async def create_offer(data: s.OfferIn, session: SessionDep, p: Writer) -> s.OfferOut:
    row = await offers.create_offer(session, p.outlet_id, **data.model_dump())
    return await _offer_out(session, row)


@router.patch("/offers/{offer_id}")
async def patch_offer(
    offer_id: uuid.UUID, data: s.OfferPatch, session: SessionDep, p: Writer
) -> s.OfferOut:
    row = await session.get(Offer, offer_id)
    if row is None or row.outlet_id != p.outlet_id:
        raise NotFound("Offer not found")
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(row, key, value)
    return await _offer_out(session, row)


# ---- campaigns ---------------------------------------------------------------------------------


@router.get("/campaigns")
async def list_campaigns(
    session: SessionDep, p: Reader, status: str | None = None
) -> list[s.CampaignOut]:
    q = select(Campaign).where(Campaign.outlet_id == p.outlet_id)
    if status:
        q = q.where(Campaign.status == status)
    return [_campaign_out(r) for r in await session.scalars(q.order_by(Campaign.created_at.desc()))]


@router.post("/campaigns", status_code=201)
async def create_campaign(data: s.CampaignIn, session: SessionDep, p: Writer) -> s.CampaignOut:
    row = await service.create_campaign(
        session,
        p.outlet_id,
        name=data.name,
        goal=data.goal,
        template=data.template,
        message=data.message,
        rules=_dump(data.rules),
        offer_spec=data.offer.model_dump() if data.offer else None,
        offer_id=data.offer_id,
        send_at=data.send_at,
        created_by=p.user_id,
    )
    return _campaign_out(row)


@router.post(
    "/campaigns/plan", status_code=201, dependencies=[Depends(limit("campaign-plan", 5, 3600))]
)
async def plan_campaigns(session: SessionDep, p: Writer) -> s.PlanOut:
    outlet = await session.get(Outlet, p.outlet_id)
    assert outlet is not None
    drafts, rejected = await planner.plan(session, outlet, created_by=p.user_id)
    return s.PlanOut(drafts=[_campaign_out(d) for d in drafts], rejected=rejected)


@router.get("/campaigns/{campaign_id}")
async def get_campaign(campaign_id: uuid.UUID, session: SessionDep, p: Reader) -> s.CampaignOut:
    row = await service.get_campaign(session, p.outlet_id, campaign_id)
    return _campaign_out(row, await service.stats(session, row))


@router.post("/campaigns/{campaign_id}/approve")
async def approve_campaign(
    campaign_id: uuid.UUID, session: SessionDep, p: Approver
) -> s.CampaignOut:
    row = await service.get_campaign(session, p.outlet_id, campaign_id)
    await service.approve(session, row, p.user_id)
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="campaign.approve",
        entity="campaign",
        entity_id=row.id,
        data={"audience": row.audience_size, "status": row.status},
    )
    return _campaign_out(row)


@router.post("/campaigns/{campaign_id}/reject")
async def reject_campaign(
    campaign_id: uuid.UUID, session: SessionDep, p: Approver
) -> s.CampaignOut:
    row = await service.get_campaign(session, p.outlet_id, campaign_id)
    service.reject(row)
    return _campaign_out(row)


# ---- journeys ----------------------------------------------------------------------------------


def _journey_out(row: Journey) -> s.JourneyOut:
    return s.JourneyOut(
        id=row.id,
        kind=row.kind,
        message=row.message,
        offer_kind=row.offer_kind,
        offer_value=row.offer_value,
        valid_days=row.valid_days,
        inactive_days=row.inactive_days,
        active=row.active,
        approved=row.approved_by is not None,
    )


async def _journey(session: SessionDep, p: StaffPrincipal, journey_id: uuid.UUID) -> Journey:
    row = await session.get(Journey, journey_id)
    if row is None or row.outlet_id != p.outlet_id:
        raise NotFound("Journey not found")
    return row


@router.get("/journeys")
async def list_journeys(session: SessionDep, p: Reader) -> list[s.JourneyOut]:
    rows = await session.scalars(
        select(Journey).where(Journey.outlet_id == p.outlet_id).order_by(Journey.kind)
    )
    return [_journey_out(r) for r in rows]


@router.post("/journeys", status_code=201)
async def create_journey(data: s.JourneyIn, session: SessionDep, p: Writer) -> s.JourneyOut:
    return _journey_out(await service.create_journey(session, p.outlet_id, **data.model_dump()))


@router.patch("/journeys/{journey_id}")
async def patch_journey(
    journey_id: uuid.UUID, data: s.JourneyPatch, session: SessionDep, p: Writer
) -> s.JourneyOut:
    row = await _journey(session, p, journey_id)
    if data.message is not None:
        service.check_content(service.JOURNEYS[row.kind][0], data.message)
        row.message, row.approved_by, row.active = (
            data.message,
            None,
            False,
        )  # a new text needs a new approval
    if data.active is not None:
        if data.active and row.approved_by is None:
            raise Conflict("Get this journey approved before switching it on", code="not_approved")
        row.active = data.active
    return _journey_out(row)


@router.post("/journeys/{journey_id}/approve")
async def approve_journey(journey_id: uuid.UUID, session: SessionDep, p: Approver) -> s.JourneyOut:
    row = await _journey(session, p, journey_id)
    row.approved_by, row.active = p.user_id, True
    audit(
        session,
        outlet_id=p.outlet_id,
        actor=p,
        action="journey.approve",
        entity="journey",
        entity_id=row.id,
        data={},
    )
    return _journey_out(row)


# ---- offer codes on a bill ---------------------------------------------------------------------


@router.post("/bills/{bill_id}/offer", status_code=201)
async def apply_offer(
    bill_id: uuid.UUID, data: s.ApplyOfferIn, session: SessionDep, p: Biller
) -> bs.BillOut:
    bill = await billing.get_bill(session, p.outlet_id, bill_id, lock=True)
    await offers.apply_code(session, bill, data.code)
    return await billing.bill_out(session, bill)


@guest.post("/bill/offer", status_code=201, dependencies=[Depends(limit("guest-offer", 10, 600))])
async def guest_apply_offer(data: s.ApplyOfferIn, session: SessionDep, g: Guest) -> bs.BillOut:
    sitting = await session.get(SeatingSession, g.session_id)
    if sitting is None:
        raise NotFound("Session not found")
    bill = await billing.bill_for_session(session, sitting.outlet_id, sitting)
    bill = await billing.get_bill(session, bill.outlet_id, bill.id, lock=True)
    await offers.apply_code(session, bill, data.code)
    return await billing.bill_out(session, bill)
