"""Imports every model module so Alembic and the test schema see all tables."""

from app.core import models as core_models

__all__ = ["core_models"]
