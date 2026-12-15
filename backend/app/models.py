"""Imports every model module so Alembic and the test schema see all tables."""

from app.billing import models as billing_models
from app.campaigns import models as campaigns_models
from app.catalog import models as catalog_models
from app.core import models as core_models
from app.customers import models as customers_models
from app.floor import models as floor_models
from app.inventory import models as inventory_models
from app.messaging import models as messaging_models
from app.orders import models as orders_models
from app.printing import models as printing_models
from app.staff import models as staff_models

__all__ = [
    "billing_models",
    "campaigns_models",
    "catalog_models",
    "core_models",
    "customers_models",
    "floor_models",
    "inventory_models",
    "messaging_models",
    "orders_models",
    "printing_models",
    "staff_models",
]
