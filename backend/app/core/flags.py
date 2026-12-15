"""Per-outlet feature flags and settings with typed defaults."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Forbidden, Unprocessable
from app.core.models import FeatureFlag, Setting

FLAG_DEFAULTS: dict[str, bool] = {
    "qr_ordering": True,
    "kitchen_display": True,
    "billing": True,
    "reservations": True,
    "inventory": True,
    "auto_sold_out": True,
    "loyalty": True,
    "wallet": True,
    "campaigns": True,
    "staff_payroll": True,
    "printing": True,
    "takeaway_delivery": False,
    "coexistence_mode": False,
}

SETTING_DEFAULTS: dict[str, Any] = {
    "prep_target_minutes": 15,
    "auto_accept_orders": True,
    "inventory.deduct_on": "placed",
    "prices_include_tax": False,
    "service_charge_percent": 0,
    "payments.provider": "sandbox",
    "staff.standard_day_minutes": 480,
    "staff.late_grace_minutes": 10,
    "staff.tip_mode": "waiter",
    "staff.leave_allowance": {"casual": 12, "sick": 6, "paid": 15},
    "google_review_link": "",
    "owner_phone": "",
    "large_order_alert_paise": 500000,
    "waiter_call_alert_minutes": 3,
    "orders.max_per_table_window": 10,
    "orders.window_minutes": 10,
    "requests.cooldown_seconds": 120,
    "loyalty.points_per_rupee": 1,
    "loyalty.paise_per_point": 10,
    "loyalty.min_redeem_points": 100,
    "loyalty.expiry_days": 365,
    "loyalty.tiers": [
        {"name": "Silver", "min_spend": 0},
        {"name": "Gold", "min_spend": 1000000},
        {"name": "Platinum", "min_spend": 5000000},
    ],
    "wallet.topup_bonus_percent": 10,
    "campaigns.paused": False,
    "campaigns.weekly_cap": 2,
    "campaigns.quiet_start_hour": 21,
    "campaigns.quiet_end_hour": 9,
    "campaigns.monthly_budget_paise": 200000,
    "campaigns.cost_per_message_paise": 80,
    "reservations.hold_minutes": 15,
}


async def is_enabled(session: AsyncSession, outlet_id: uuid.UUID, key: str) -> bool:
    if key not in FLAG_DEFAULTS:
        raise Unprocessable(f"Unknown feature flag: {key}")
    row = await session.get(FeatureFlag, (outlet_id, key))
    return row.enabled if row else FLAG_DEFAULTS[key]


async def require_flag(session: AsyncSession, outlet_id: uuid.UUID, key: str) -> None:
    if not await is_enabled(session, outlet_id, key):
        raise Forbidden(f"The {key} feature is switched off for this outlet", code="feature_off")


async def all_flags(session: AsyncSession, outlet_id: uuid.UUID) -> dict[str, bool]:
    rows = (
        await session.scalars(select(FeatureFlag).where(FeatureFlag.outlet_id == outlet_id))
    ).all()
    return {**FLAG_DEFAULTS, **{r.key: r.enabled for r in rows}}


async def set_flag(session: AsyncSession, outlet_id: uuid.UUID, key: str, enabled: bool) -> None:
    if key not in FLAG_DEFAULTS:
        raise Unprocessable(f"Unknown feature flag: {key}")
    stmt = insert(FeatureFlag).values(outlet_id=outlet_id, key=key, enabled=enabled)
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=["outlet_id", "key"], set_={"enabled": stmt.excluded.enabled}
        )
    )


async def get_setting(session: AsyncSession, outlet_id: uuid.UUID, key: str) -> Any:
    if key not in SETTING_DEFAULTS:
        raise Unprocessable(f"Unknown setting: {key}")
    row = await session.get(Setting, (outlet_id, key))
    return row.value if row else SETTING_DEFAULTS[key]


async def all_settings(session: AsyncSession, outlet_id: uuid.UUID) -> dict[str, Any]:
    rows = (await session.scalars(select(Setting).where(Setting.outlet_id == outlet_id))).all()
    return {**SETTING_DEFAULTS, **{r.key: r.value for r in rows}}


def _matches(default: Any, value: Any) -> bool:
    if isinstance(default, bool):
        return isinstance(value, bool)
    if isinstance(default, str):
        return isinstance(value, str)
    return isinstance(value, int | float) and not isinstance(value, bool)


async def set_setting(session: AsyncSession, outlet_id: uuid.UUID, key: str, value: Any) -> None:
    if key not in SETTING_DEFAULTS:
        raise Unprocessable(f"Unknown setting: {key}")
    if not _matches(SETTING_DEFAULTS[key], value):
        raise Unprocessable(f"Setting {key} has the wrong type")
    stmt = insert(Setting).values(outlet_id=outlet_id, key=key, value=value)
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=["outlet_id", "key"], set_={"value": stmt.excluded.value}
        )
    )
