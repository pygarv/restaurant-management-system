"""Auth, outlets, settings, flags, devices, roles and the audit log."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Cookie, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.config import get_settings
from app.core import flags, identity
from app.core.audit import audit
from app.core.auth import Device_, Staff, require
from app.core.errors import NotFound, Unauthorized
from app.core.models import AuditLog, Device, Outlet, Role, User, UserOutlet
from app.core.permissions import PERMISSIONS
from app.core.principals import StaffPrincipal
from app.core.schemas import OutletOut, RoleOut, UserOut
from app.core.security import digest, new_token
from app.db import SessionDep

router = APIRouter()
REFRESH_COOKIE = "rms_refresh"


class LoginIn(BaseModel):
    identifier: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=1, max_length=200)


class PinLoginIn(BaseModel):
    user_id: uuid.UUID
    pin: str = Field(pattern=r"^\d{4,6}$")


class RefreshIn(BaseModel):
    refresh_token: str | None = None


class SessionOut(BaseModel):
    access_token: str
    refresh_token: str
    user: UserOut
    role: str
    permissions: list[str]
    outlets: list[OutletOut]


async def _session_out(session: SessionDep, response: Response, user: User) -> SessionOut:
    access, refresh = await identity.start_session(session, user)
    role = await session.get(Role, user.role_id)
    assert role is not None
    outlets = (
        await session.scalars(
            select(Outlet)
            .join(UserOutlet, UserOutlet.outlet_id == Outlet.id)
            .where(UserOutlet.user_id == user.id)
        )
    ).all()
    settings = get_settings()
    response.set_cookie(
        REFRESH_COOKIE,
        refresh,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        max_age=settings.refresh_ttl_days * 86400,
        path="/api/v1/auth",
    )
    return SessionOut(
        access_token=access,
        refresh_token=refresh,
        user=UserOut.model_validate(user),
        role=role.name,
        permissions=list(role.permissions),
        outlets=[OutletOut.model_validate(o) for o in outlets],
    )


auth = APIRouter(prefix="/auth", tags=["auth"])


@auth.post("/login")
async def login(body: LoginIn, session: SessionDep, response: Response) -> SessionOut:
    user = await identity.login_password(session, body.identifier, body.password)
    return await _session_out(session, response, user)


@auth.get("/device-users")
async def device_users(session: SessionDep, device: Device_) -> list[dict[str, Any]]:
    """People who can sign in by PIN on this shared device."""
    rows = (
        await session.execute(
            select(User, Role.name)
            .join(Role, Role.id == User.role_id)
            .join(UserOutlet, UserOutlet.user_id == User.id)
            .where(
                UserOutlet.outlet_id == device.outlet_id,
                User.active.is_(True),
                User.pin_hash.is_not(None),
            )
            .order_by(User.name)
        )
    ).all()
    return [{"id": str(u.id), "name": u.name, "role": role} for u, role in rows]


@auth.post("/pin-login")
async def pin_login(
    body: PinLoginIn, session: SessionDep, response: Response, device: Device_
) -> SessionOut:
    user = await identity.login_pin(session, device.outlet_id, body.user_id, body.pin)
    return await _session_out(session, response, user)


@auth.post("/refresh")
async def refresh(
    body: RefreshIn,
    session: SessionDep,
    response: Response,
    cookie: Annotated[str | None, Cookie(alias=REFRESH_COOKIE)] = None,
) -> SessionOut:
    token = body.refresh_token or cookie
    if not token:
        raise Unauthorized("No session to refresh")
    user, _, _ = await identity.rotate_refresh(session, token)
    return await _session_out(session, response, user)


@auth.post("/logout", status_code=204)
async def logout(
    body: RefreshIn,
    session: SessionDep,
    response: Response,
    cookie: Annotated[str | None, Cookie(alias=REFRESH_COOKIE)] = None,
) -> None:
    token = body.refresh_token or cookie
    if token:
        await identity.revoke_refresh(session, token)
    response.delete_cookie(REFRESH_COOKIE, path="/api/v1/auth")


@auth.get("/me")
async def me(session: SessionDep, principal: Staff) -> dict[str, Any]:
    user = await session.get(User, principal.user_id)
    if user is None:
        raise NotFound("Account not found")
    return {
        "user": UserOut.model_validate(user),
        "role": principal.role,
        "permissions": sorted(principal.permissions),
        "active_outlet_id": str(principal.outlet_id),
    }


router.include_router(auth)

# ---- outlets -----------------------------------------------------------------------------------

outlets = APIRouter(tags=["outlets"])
Admin = Annotated[StaffPrincipal, Depends(require("settings.write"))]


class OutletIn(BaseModel):
    code: str = Field(min_length=2, max_length=16, pattern=r"^[A-Za-z0-9]+$")
    name: str = Field(min_length=1, max_length=120)
    legal_name: str | None = None
    gstin: str | None = Field(default=None, pattern=r"^[0-9A-Z]{15}$")
    address: str | None = None
    state_code: str | None = Field(default=None, pattern=r"^\d{2}$")
    timezone: str | None = None


class OutletPatch(BaseModel):
    name: str | None = None
    legal_name: str | None = None
    gstin: str | None = Field(default=None, pattern=r"^[0-9A-Z]{15}$")
    address: str | None = None
    state_code: str | None = Field(default=None, pattern=r"^\d{2}$")
    active: bool | None = None


@outlets.get("/outlets")
async def list_outlets(session: SessionDep, principal: Staff) -> list[OutletOut]:
    rows = (await session.scalars(select(Outlet).where(Outlet.id.in_(principal.outlet_ids)))).all()
    return [OutletOut.model_validate(o) for o in rows]


@outlets.post("/outlets", status_code=201)
async def create_outlet(body: OutletIn, session: SessionDep, principal: Admin) -> OutletOut:
    outlet = await identity.create_outlet(
        session, code=body.code, name=body.name, gstin=body.gstin, timezone=body.timezone
    )
    outlet.legal_name, outlet.address, outlet.state_code = (
        body.legal_name,
        body.address,
        body.state_code,
    )
    session.add(UserOutlet(user_id=principal.user_id, outlet_id=outlet.id))
    audit(
        session,
        outlet_id=outlet.id,
        actor=principal,
        action="outlet.create",
        entity="outlet",
        entity_id=outlet.id,
    )
    return OutletOut.model_validate(outlet)


@outlets.patch("/outlets/{outlet_id}")
async def update_outlet(
    outlet_id: uuid.UUID, body: OutletPatch, session: SessionDep, principal: Admin
) -> OutletOut:
    if outlet_id not in principal.outlet_ids:
        raise NotFound("Outlet not found")
    outlet = await session.get(Outlet, outlet_id)
    assert outlet is not None
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(outlet, field, value)
    audit(
        session,
        outlet_id=outlet.id,
        actor=principal,
        action="outlet.update",
        entity="outlet",
        entity_id=outlet.id,
        data=body.model_dump(exclude_unset=True),
    )
    return OutletOut.model_validate(outlet)


# ---- settings and flags ------------------------------------------------------------------------


class ValueIn(BaseModel):
    value: Any


class FlagIn(BaseModel):
    enabled: bool


@outlets.get("/settings")
async def get_settings_(session: SessionDep, principal: Staff) -> dict[str, Any]:
    return await flags.all_settings(session, principal.outlet_id)


@outlets.put("/settings/{key}")
async def put_setting(
    key: str, body: ValueIn, session: SessionDep, principal: Admin
) -> dict[str, Any]:
    await flags.set_setting(session, principal.outlet_id, key, body.value)
    audit(
        session,
        outlet_id=principal.outlet_id,
        actor=principal,
        action="setting.update",
        entity="setting",
        entity_id=key,
        data={"value": body.value},
    )
    return await flags.all_settings(session, principal.outlet_id)


@outlets.get("/flags")
async def get_flags(session: SessionDep, principal: Staff) -> dict[str, bool]:
    return await flags.all_flags(session, principal.outlet_id)


@outlets.put("/flags/{key}")
async def put_flag(
    key: str, body: FlagIn, session: SessionDep, principal: Admin
) -> dict[str, bool]:
    await flags.set_flag(session, principal.outlet_id, key, body.enabled)
    audit(
        session,
        outlet_id=principal.outlet_id,
        actor=principal,
        action="flag.update",
        entity="flag",
        entity_id=key,
        data={"enabled": body.enabled},
    )
    return await flags.all_flags(session, principal.outlet_id)


# ---- devices -----------------------------------------------------------------------------------


class DeviceIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    kind: str = Field(pattern=r"^(counter|kds|printer_agent|tablet)$")


class DeviceOut(BaseModel):
    id: uuid.UUID
    name: str
    kind: str
    active: bool


class DeviceCreated(DeviceOut):
    token: str


DeviceAdmin = Annotated[StaffPrincipal, Depends(require("devices.manage"))]


@outlets.post("/devices", status_code=201)
async def register_device(
    body: DeviceIn, session: SessionDep, principal: DeviceAdmin
) -> DeviceCreated:
    """The token is shown once. Store it on the device."""
    token = new_token()
    device = Device(
        outlet_id=principal.outlet_id, name=body.name, kind=body.kind, token_hash=digest(token)
    )
    session.add(device)
    await session.flush()
    audit(
        session,
        outlet_id=principal.outlet_id,
        actor=principal,
        action="device.register",
        entity="device",
        entity_id=device.id,
        data={"kind": body.kind},
    )
    return DeviceCreated(
        id=device.id, name=device.name, kind=device.kind, active=device.active, token=token
    )


@outlets.get("/devices")
async def list_devices(session: SessionDep, principal: DeviceAdmin) -> list[DeviceOut]:
    rows = (
        await session.scalars(
            select(Device).where(Device.outlet_id == principal.outlet_id).order_by(Device.name)
        )
    ).all()
    return [DeviceOut(id=d.id, name=d.name, kind=d.kind, active=d.active) for d in rows]


@outlets.delete("/devices/{device_id}", status_code=204)
async def deactivate_device(
    device_id: uuid.UUID, session: SessionDep, principal: DeviceAdmin
) -> None:
    device = await session.get(Device, device_id)
    if device is None or device.outlet_id != principal.outlet_id:
        raise NotFound("Device not found")
    device.active = False
    audit(
        session,
        outlet_id=principal.outlet_id,
        actor=principal,
        action="device.deactivate",
        entity="device",
        entity_id=device.id,
    )


# ---- roles and audit ---------------------------------------------------------------------------


@outlets.get("/roles")
async def list_roles(
    session: SessionDep, principal: Annotated[StaffPrincipal, Depends(require("staff.read"))]
) -> list[RoleOut]:
    rows = (await session.scalars(select(Role).order_by(Role.name))).all()
    return [RoleOut.model_validate(r) for r in rows]


@outlets.get("/permissions")
async def list_permissions(principal: Staff) -> dict[str, str]:
    return PERMISSIONS


class AuditOut(BaseModel):
    id: int
    actor_type: str
    actor_id: str | None
    action: str
    entity: str
    entity_id: str | None
    data: dict[str, Any]
    at: Any


@outlets.get("/audit-log")
async def audit_log(
    session: SessionDep,
    principal: Admin,
    entity: str | None = None,
    action: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[AuditOut]:
    q = (
        select(AuditLog)
        .where(AuditLog.outlet_id == principal.outlet_id)
        .order_by(AuditLog.id.desc())
        .limit(limit)
    )
    if entity:
        q = q.where(AuditLog.entity == entity)
    if action:
        q = q.where(AuditLog.action == action)
    rows = (await session.scalars(q)).all()
    return [AuditOut.model_validate(r, from_attributes=True) for r in rows]


router.include_router(outlets)
