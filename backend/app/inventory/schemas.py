from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

Unit = Literal["g", "ml", "pc"]


class SupplierIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    phone: str | None = Field(default=None, max_length=20)
    notes: str | None = None


class SupplierPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    phone: str | None = Field(default=None, max_length=20)
    notes: str | None = None
    active: bool | None = None


class SupplierOut(SupplierIn):
    id: uuid.UUID
    active: bool


class IngredientIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    unit: Unit
    kind: Literal["raw", "prepared"] = "raw"
    low_threshold: float = Field(default=0, ge=0)
    unit_cost: float = Field(default=0, ge=0, description="Paise per unit")
    yield_qty: float = Field(default=1, gt=0)
    supplier_id: uuid.UUID | None = None


class IngredientPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    low_threshold: float | None = Field(default=None, ge=0)
    unit_cost: float | None = Field(default=None, ge=0)
    yield_qty: float | None = Field(default=None, gt=0)
    supplier_id: uuid.UUID | None = None
    active: bool | None = None


class IngredientOut(BaseModel):
    id: uuid.UUID
    name: str
    unit: str
    kind: str
    stock: float
    low_threshold: float
    unit_cost: float
    yield_qty: float
    supplier_id: uuid.UUID | None
    active: bool
    low: bool


class RecipeLineIn(BaseModel):
    ingredient_id: uuid.UUID
    quantity: float = Field(gt=0)
    variant_id: uuid.UUID | None = None


class RecipeIn(BaseModel):
    lines: list[RecipeLineIn] = Field(max_length=60)


class RecipeLineOut(BaseModel):
    ingredient_id: uuid.UUID
    ingredient_name: str
    unit: str
    quantity: float
    variant_id: uuid.UUID | None
    cost: float


class RecipeOut(BaseModel):
    lines: list[RecipeLineOut]
    cost: float


class PurchaseLineIn(BaseModel):
    ingredient_id: uuid.UUID
    quantity: float = Field(gt=0)
    cost: int = Field(ge=0, description="Paise for the whole line")


class PurchaseIn(BaseModel):
    supplier_id: uuid.UUID | None = None
    invoice_no: str | None = Field(default=None, max_length=40)
    received_on: date | None = None
    note: str | None = Field(default=None, max_length=200)
    lines: list[PurchaseLineIn] = Field(min_length=1, max_length=100)


class PurchaseOut(BaseModel):
    id: uuid.UUID
    supplier_id: uuid.UUID | None
    invoice_no: str | None
    received_on: date
    total: int
    note: str | None
    lines: list[PurchaseLineIn]


class WastageIn(BaseModel):
    ingredient_id: uuid.UUID
    quantity: float = Field(gt=0)
    reason: str = Field(min_length=1, max_length=200)


class AdjustIn(BaseModel):
    delta: float
    note: str = Field(min_length=1, max_length=200)


class CountLineIn(BaseModel):
    ingredient_id: uuid.UUID
    counted: float = Field(ge=0)


class CountIn(BaseModel):
    note: str | None = Field(default=None, max_length=200)
    lines: list[CountLineIn] = Field(min_length=1, max_length=500)


class CountVariance(BaseModel):
    ingredient_id: uuid.UUID
    name: str
    expected: float
    counted: float
    variance: float
    value: float  # paise


class MovementOut(BaseModel):
    id: int
    ingredient_id: uuid.UUID
    delta: float
    balance_after: float
    reason: str
    note: str | None
    created_at: datetime


class FoodCostRow(BaseModel):
    item_id: uuid.UUID
    name: str
    price: int
    cost: float
    margin_percent: float | None


class ConsumptionRow(BaseModel):
    ingredient_id: uuid.UUID
    name: str
    unit: str
    used: float
    wasted: float
    cost: float
