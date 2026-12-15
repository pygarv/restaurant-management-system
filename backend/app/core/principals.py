"""Who is calling: staff, a guest at a table, or a registered device."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from app.core.permissions import has_permission


@dataclass(frozen=True)
class StaffPrincipal:
    user_id: uuid.UUID
    role: str
    permissions: frozenset[str]
    outlet_ids: tuple[uuid.UUID, ...]
    outlet_id: uuid.UUID

    def can(self, permission: str) -> bool:
        return has_permission(self.permissions, permission)


@dataclass(frozen=True)
class GuestPrincipal:
    outlet_id: uuid.UUID
    table_id: uuid.UUID
    session_id: uuid.UUID
    customer_id: uuid.UUID | None = None


@dataclass(frozen=True)
class DevicePrincipal:
    device_id: uuid.UUID
    outlet_id: uuid.UUID
    kind: str
