"""Audit trail for money and permission-sensitive actions."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.models import AuditLog
from app.core.principals import GuestPrincipal, StaffPrincipal


def audit(
    session: AsyncSession,
    *,
    outlet_id: uuid.UUID | None,
    actor: StaffPrincipal | GuestPrincipal | str,
    action: str,
    entity: str,
    entity_id: object | None = None,
    data: dict[str, Any] | None = None,
) -> None:
    if isinstance(actor, StaffPrincipal):
        actor_type, actor_id = "staff", str(actor.user_id)
    elif isinstance(actor, GuestPrincipal):
        actor_type, actor_id = "guest", str(actor.session_id)
    else:
        actor_type, actor_id = actor, None
    session.add(
        AuditLog(
            outlet_id=outlet_id,
            actor_type=actor_type,
            actor_id=actor_id,
            action=action,
            entity=entity,
            entity_id=str(entity_id) if entity_id is not None else None,
            data=data or {},
        )
    )
