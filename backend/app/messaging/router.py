"""Messaging API for staff and the WhatsApp webhook."""

from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from sqlalchemy import func, select

from app.config import get_settings
from app.core.auth import require
from app.core.errors import Forbidden
from app.core.phone import mask_phone
from app.core.principals import StaffPrincipal
from app.core.security import decrypt
from app.db import SessionDep
from app.messaging import schemas as s
from app.messaging import service
from app.messaging.models import OutboundMessage
from app.messaging.templates import TEMPLATES

router = APIRouter(tags=["messaging"])

Reader = Annotated[StaffPrincipal, Depends(require("campaigns.read"))]
Writer = Annotated[StaffPrincipal, Depends(require("campaigns.write"))]


@router.get("/messages/templates")
async def templates(p: Reader) -> list[s.TemplateOut]:
    return [
        s.TemplateOut(name=t.name, category=t.category, body=t.body, params=list(t.params))
        for t in TEMPLATES.values()
    ]


@router.get("/messages")
async def list_messages(
    session: SessionDep,
    p: Reader,
    status: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[s.MessageOut]:
    q = select(OutboundMessage).where(OutboundMessage.outlet_id == p.outlet_id)
    if status:
        q = q.where(OutboundMessage.status == status)
    rows = await session.scalars(q.order_by(OutboundMessage.created_at.desc()).limit(limit))
    return [
        s.MessageOut(
            id=r.id,
            to=mask_phone(decrypt(r.to_enc)),
            template=r.template,
            category=r.category,
            status=r.status,
            skip_reason=r.skip_reason,
            error=r.error,
            attempts=r.attempts,
            campaign_id=r.campaign_id,
            created_at=r.created_at,
            sent_at=r.sent_at,
            delivered_at=r.delivered_at,
            read_at=r.read_at,
        )
        for r in rows
    ]


@router.get("/messages/stats")
async def stats(session: SessionDep, p: Reader) -> dict[str, int]:
    rows = await session.execute(
        select(OutboundMessage.status, func.count())
        .where(OutboundMessage.outlet_id == p.outlet_id)
        .group_by(OutboundMessage.status)
    )
    return {status: count for status, count in rows.tuples().all()}


@router.post("/messages/test", status_code=201)
async def send_test(data: s.TestMessageIn, session: SessionDep, p: Writer) -> dict[str, str]:
    """Send a template to a number you control, to check the setup."""
    row = await service.enqueue(
        session, p.outlet_id, data.phone, data.template, data.params, needs_consent=False
    )
    await service.send_batch(session, only=[row.id])
    return {"id": str(row.id), "status": row.status}


@router.post("/messages/process")
async def process_queue(session: SessionDep, p: Writer) -> dict[str, int]:
    """Send whatever is due now, without waiting for the background job."""
    return {"attempted": await service.send_batch(session)}


# ---- WhatsApp webhook --------------------------------------------------------------------------


@router.get("/webhooks/whatsapp")
async def verify(
    mode: Annotated[str | None, Query(alias="hub.mode")] = None,
    token: Annotated[str | None, Query(alias="hub.verify_token")] = None,
    challenge: Annotated[str | None, Query(alias="hub.challenge")] = None,
) -> Response:
    """Meta calls this once when the webhook is set up."""
    if mode == "subscribe" and token == get_settings().whatsapp_verify_token and challenge:
        return Response(challenge, media_type="text/plain")
    raise Forbidden("Verification failed")


@router.post("/webhooks/whatsapp")
async def receive(
    request: Request,
    session: SessionDep,
    x_hub_signature_256: Annotated[str | None, Header()] = None,
) -> dict[str, bool]:
    body = await request.body()
    service.verify_signature(body, x_hub_signature_256)
    payload: dict[str, Any] = json.loads(body or b"{}")
    await service.handle_webhook(session, payload)
    return {"ok": True}
