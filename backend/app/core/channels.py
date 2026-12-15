"""Which realtime channels a principal may listen to."""

from __future__ import annotations

import uuid

from app.core.principals import GuestPrincipal, StaffPrincipal

# Staff channels look like outlet:<outlet id>:<topic>[:<detail>]. The topic maps to a permission.
TOPIC_PERMISSION = {
    "kitchen": "kitchen.read",
    "floor": "floor.read",
    "requests": "orders.read",
    "orders": "orders.read",
    "billing": "billing.read",
    "alerts": "reports.read",
    "reservations": "reservations.read",
}


def authorize(principal: StaffPrincipal | GuestPrincipal, channel: str) -> bool:
    parts = channel.split(":")
    if isinstance(principal, GuestPrincipal):
        return parts == ["session", str(principal.session_id)]
    if len(parts) < 3 or parts[0] != "outlet":
        return False
    try:
        outlet_id = uuid.UUID(parts[1])
    except ValueError:
        return False
    permission = TOPIC_PERMISSION.get(parts[2])
    return (
        outlet_id in principal.outlet_ids and permission is not None and principal.can(permission)
    )
