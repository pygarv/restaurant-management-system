"""Authentication: tokens, principals, and the permission dependency."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Annotated

from fastapi import Depends, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select

from app.config import get_settings
from app.core.errors import Forbidden, Unauthorized
from app.core.models import Device
from app.core.principals import DevicePrincipal, GuestPrincipal, StaffPrincipal
from app.core.security import decode_jwt, digest, encode_jwt
from app.db import SessionDep, utcnow

_bearer = HTTPBearer(auto_error=False)
Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]


def issue_staff_token(
    user_id: uuid.UUID, role: str, permissions: list[str], outlet_ids: list[uuid.UUID]
) -> str:
    claims = {
        "typ": "staff",
        "sub": str(user_id),
        "role": role,
        "perms": permissions,
        "outlets": [str(o) for o in outlet_ids],
    }
    return encode_jwt(claims, timedelta(minutes=get_settings().access_ttl_minutes))


def issue_guest_token(
    outlet_id: uuid.UUID,
    table_id: uuid.UUID,
    session_id: uuid.UUID,
    customer_id: uuid.UUID | None = None,
) -> str:
    claims = {
        "typ": "guest",
        "outlet": str(outlet_id),
        "table": str(table_id),
        "session": str(session_id),
        "customer": str(customer_id) if customer_id else None,
    }
    return encode_jwt(claims, timedelta(hours=get_settings().guest_ttl_hours))


def _claims(creds: HTTPAuthorizationCredentials | None, typ: str) -> dict[str, object]:
    if creds is None:
        raise Unauthorized("Sign in required")
    claims = decode_jwt(creds.credentials)
    if claims.get("typ") != typ:
        raise Unauthorized("Wrong kind of token for this endpoint")
    return claims


def current_staff(
    creds: Credentials, x_outlet_id: Annotated[str | None, Header()] = None
) -> StaffPrincipal:
    claims = _claims(creds, "staff")
    outlets = tuple(uuid.UUID(o) for o in claims["outlets"])  # type: ignore[attr-defined]
    if not outlets:
        raise Forbidden("This account has no outlet")
    active = outlets[0]
    if x_outlet_id:
        try:
            wanted = uuid.UUID(x_outlet_id)
        except ValueError as exc:
            raise Forbidden("Invalid outlet") from exc
        if wanted not in outlets:
            raise Forbidden("No access to that outlet")
        active = wanted
    return StaffPrincipal(
        user_id=uuid.UUID(str(claims["sub"])),
        role=str(claims["role"]),
        permissions=frozenset(claims["perms"]),  # type: ignore[call-overload]
        outlet_ids=outlets,
        outlet_id=active,
    )


def current_guest(creds: Credentials) -> GuestPrincipal:
    claims = _claims(creds, "guest")
    customer = claims.get("customer")
    return GuestPrincipal(
        outlet_id=uuid.UUID(str(claims["outlet"])),
        table_id=uuid.UUID(str(claims["table"])),
        session_id=uuid.UUID(str(claims["session"])),
        customer_id=uuid.UUID(str(customer)) if customer else None,
    )


async def current_device(
    session: SessionDep, x_device_token: Annotated[str | None, Header()] = None
) -> DevicePrincipal:
    if not x_device_token:
        raise Unauthorized("Device token required")
    device = await session.scalar(
        select(Device).where(Device.token_hash == digest(x_device_token), Device.active.is_(True))
    )
    if device is None:
        raise Unauthorized("Unknown device")
    device.last_seen_at = utcnow()
    return DevicePrincipal(device_id=device.id, outlet_id=device.outlet_id, kind=device.kind)


Staff = Annotated[StaffPrincipal, Depends(current_staff)]
Guest = Annotated[GuestPrincipal, Depends(current_guest)]
Device_ = Annotated[DevicePrincipal, Depends(current_device)]


def require(*permissions: str) -> Callable[[StaffPrincipal], StaffPrincipal]:
    """Dependency factory: the caller must hold every listed permission."""

    def check(principal: Staff) -> StaffPrincipal:
        missing = [p for p in permissions if not principal.can(p)]
        if missing:
            raise Forbidden(f"Missing permission: {', '.join(missing)}")
        return principal

    return check
