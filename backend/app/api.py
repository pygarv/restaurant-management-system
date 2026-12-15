"""Collects every module router under /api/v1."""

from __future__ import annotations

from fastapi import APIRouter

from app.billing import router as billing_router
from app.campaigns import router as campaigns_router
from app.catalog import router as catalog_router
from app.core import router as core_router
from app.core import ws
from app.customers import router as customers_router
from app.floor import router as floor_router
from app.guest import router as guest_router
from app.inventory import router as inventory_router
from app.kitchen import router as kitchen_router
from app.messaging import router as messaging_router
from app.orders import router as orders_router
from app.printing import router as printing_router
from app.reports import alerts as _alerts  # noqa: F401  registers hooks
from app.reports import router as reports_router
from app.staff import router as staff_router

api = APIRouter(prefix="/api/v1")
api.include_router(core_router.router)
api.include_router(catalog_router.router)
api.include_router(floor_router.router)
api.include_router(orders_router.router)
api.include_router(inventory_router.router)
api.include_router(kitchen_router.router)
api.include_router(messaging_router.router)
api.include_router(campaigns_router.router)
api.include_router(campaigns_router.guest)
api.include_router(printing_router.router)
api.include_router(staff_router.router)
api.include_router(reports_router.router)
api.include_router(billing_router.router)
api.include_router(billing_router.guest)
api.include_router(customers_router.router)
api.include_router(customers_router.guest)
api.include_router(guest_router.router)
api.include_router(ws.router)
