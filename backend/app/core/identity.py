"""Login, refresh and PIN flows, and account setup."""

from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.auth import issue_staff_token
from app.core.errors import Forbidden, Unauthorized
from app.core.models import Outlet, RefreshToken, Role, User, UserOutlet
from app.core.permissions import DEFAULT_ROLES
from app.core.security import digest, hash_secret, new_token, verify_secret
from app.db import utcnow


async def ensure_default_roles(session: AsyncSession) -> dict[str, Role]:
    roles = {r.name: r for r in (await session.scalars(select(Role))).all()}
    for name, (description, perms) in DEFAULT_ROLES.items():
        if name not in roles:
            role = Role(name=name, description=description, permissions=list(perms), system=True)
            session.add(role)
            roles[name] = role
    await session.flush()
    return roles


async def create_user(
    session: AsyncSession,
    *,
    name: str,
    role: str,
    outlet_ids: list[uuid.UUID],
    email: str | None = None,
    phone: str | None = None,
    password: str | None = None,
    pin: str | None = None,
) -> User:
    role_row = await session.scalar(select(Role).where(Role.name == role))
    if role_row is None:
        raise Forbidden(f"Unknown role: {role}")
    user = User(
        name=name,
        email=email.lower() if email else None,
        phone=phone,
        password_hash=hash_secret(password) if password else None,
        pin_hash=hash_secret(pin) if pin else None,
        role_id=role_row.id,
    )
    session.add(user)
    await session.flush()
    for outlet_id in outlet_ids:
        session.add(UserOutlet(user_id=user.id, outlet_id=outlet_id))
    await session.flush()
    return user


async def _find_user(session: AsyncSession, identifier: str) -> User | None:
    ident = identifier.strip()
    return await session.scalar(
        select(User).where((User.email == ident.lower()) | (User.phone == ident))
    )


def _check_locked(user: User) -> None:
    if user.locked_until and user.locked_until > utcnow():
        raise Unauthorized("Too many attempts. Try again later.", code="locked")


async def _register_failure(session: AsyncSession, user: User) -> None:
    settings = get_settings()
    user.failed_attempts += 1
    if user.failed_attempts >= settings.max_failed_logins:
        user.locked_until = utcnow() + timedelta(minutes=settings.lockout_minutes)
        user.failed_attempts = 0
    # The failure must survive the error response, so persist it now.
    await session.commit()


async def _success(user: User) -> None:
    user.failed_attempts = 0
    user.locked_until = None
    user.last_login_at = utcnow()


async def login_password(session: AsyncSession, identifier: str, password: str) -> User:
    user = await _find_user(session, identifier)
    if user is None or not user.active or not user.password_hash:
        raise Unauthorized("Wrong email, phone or password")
    _check_locked(user)
    if not verify_secret(user.password_hash, password):
        await _register_failure(session, user)
        raise Unauthorized("Wrong email, phone or password")
    await _success(user)
    return user


async def login_pin(
    session: AsyncSession, outlet_id: uuid.UUID, user_id: uuid.UUID, pin: str
) -> User:
    user = await session.get(User, user_id)
    if user is None or not user.active or not user.pin_hash:
        raise Unauthorized("Wrong PIN")
    if await session.get(UserOutlet, (user.id, outlet_id)) is None:
        raise Unauthorized("Wrong PIN")
    _check_locked(user)
    if not verify_secret(user.pin_hash, pin):
        await _register_failure(session, user)
        raise Unauthorized("Wrong PIN")
    await _success(user)
    return user


async def start_session(session: AsyncSession, user: User) -> tuple[str, str]:
    """Return an access token and a new refresh token for the user."""
    role = await session.get(Role, user.role_id)
    assert role is not None
    outlet_ids = list(
        (
            await session.scalars(select(UserOutlet.outlet_id).where(UserOutlet.user_id == user.id))
        ).all()
    )
    access = issue_staff_token(user.id, role.name, list(role.permissions), outlet_ids)
    refresh = new_token()
    session.add(
        RefreshToken(
            user_id=user.id,
            token_hash=digest(refresh),
            expires_at=utcnow() + timedelta(days=get_settings().refresh_ttl_days),
        )
    )
    await session.flush()
    return access, refresh


async def rotate_refresh(session: AsyncSession, token: str) -> tuple[User, str, str]:
    row = await session.scalar(select(RefreshToken).where(RefreshToken.token_hash == digest(token)))
    if row is None or row.revoked_at or row.expires_at < utcnow():
        raise Unauthorized("Session expired. Sign in again.")
    user = await session.get(User, row.user_id)
    if user is None or not user.active:
        raise Unauthorized("Account is not active")
    row.revoked_at = utcnow()
    access, refresh = await start_session(session, user)
    return user, access, refresh


async def revoke_refresh(session: AsyncSession, token: str) -> None:
    row = await session.scalar(select(RefreshToken).where(RefreshToken.token_hash == digest(token)))
    if row and not row.revoked_at:
        row.revoked_at = utcnow()


async def create_outlet(
    session: AsyncSession,
    *,
    code: str,
    name: str,
    gstin: str | None = None,
    timezone: str | None = None,
) -> Outlet:
    outlet = Outlet(
        code=code.upper(),
        name=name,
        gstin=gstin,
        timezone=timezone or get_settings().default_timezone,
    )
    session.add(outlet)
    await session.flush()
    return outlet
