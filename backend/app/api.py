"""Collects every module router under /api/v1."""

from __future__ import annotations

from fastapi import APIRouter

from app.catalog import router as catalog_router
from app.core import router as core_router
from app.core import ws

api = APIRouter(prefix="/api/v1")
api.include_router(core_router.router)
api.include_router(catalog_router.router)
api.include_router(ws.router)
