from __future__ import annotations

import uuid
from datetime import time
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.core.schemas import ORM

GST_SLABS = {0, 500, 1200, 1800, 2800}
Channel = Literal["dine_in", "takeaway", "delivery"]


class StationIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    sort_order: int = 0
    printer_name: str | None = None


class StationPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    sort_order: int | None = None
    printer_name: str | None = None
    active: bool | None = None


class StationOut(ORM):
    id: uuid.UUID
    name: str
    sort_order: int
    printer_name: str | None
    active: bool


class CategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    sort_order: int = 0


class CategoryPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    sort_order: int | None = None
    active: bool | None = None


class CategoryOut(ORM):
    id: uuid.UUID
    name: str
    sort_order: int
    active: bool


class VariantIn(BaseModel):
    id: uuid.UUID | None = None
    name: str = Field(min_length=1, max_length=60)
    price: int = Field(ge=0)
    is_default: bool = False


class VariantOut(ORM):
    id: uuid.UUID
    name: str
    price: int
    is_default: bool
    effective_price: int | None = None


class OptionIn(BaseModel):
    id: uuid.UUID | None = None
    name: str = Field(min_length=1, max_length=80)
    price_delta: int = 0
    available: bool = True


class OptionOut(ORM):
    id: uuid.UUID
    name: str
    price_delta: int
    available: bool


class ModifierGroupIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    min_select: int = Field(default=0, ge=0)
    max_select: int = Field(default=1, ge=1)
    options: list[OptionIn] = Field(min_length=1)

    @model_validator(mode="after")
    def _bounds(self) -> ModifierGroupIn:
        if self.max_select < self.min_select or self.min_select > len(self.options):
            raise ValueError("min_select cannot exceed max_select or the number of options")
        return self


class ModifierGroupPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    min_select: int | None = Field(default=None, ge=0)
    max_select: int | None = Field(default=None, ge=1)
    options: list[OptionIn] | None = None
    active: bool | None = None


class ModifierGroupOut(ORM):
    id: uuid.UUID
    name: str
    min_select: int
    max_select: int
    active: bool
    options: list[OptionOut]


class ComponentIn(BaseModel):
    item_id: uuid.UUID
    quantity: int = Field(default=1, ge=1, le=20)


class ComponentOut(BaseModel):
    item_id: uuid.UUID
    name: str
    quantity: int


class _ItemFields(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = None
    veg: bool = True
    price: int = Field(ge=0)
    tax_rate_bp: int = 500
    hsn_code: str | None = Field(default=None, pattern=r"^\d{4,8}$")
    prep_minutes: int = Field(default=10, ge=0, le=240)
    tags: list[str] = []
    allergens: list[str] = []
    available_from: time | None = None
    available_to: time | None = None
    sort_order: int = 0

    @model_validator(mode="after")
    def _rules(self) -> _ItemFields:
        if self.tax_rate_bp not in GST_SLABS:
            raise ValueError(f"tax_rate_bp must be one of {sorted(GST_SLABS)}")
        if (self.available_from is None) != (self.available_to is None):
            raise ValueError("Set both available_from and available_to, or neither")
        return self


class ItemIn(_ItemFields):
    category_id: uuid.UUID
    station_id: uuid.UUID | None = None
    kind: Literal["dish", "combo"] = "dish"
    variants: list[VariantIn] = []
    modifier_group_ids: list[uuid.UUID] = []
    components: list[ComponentIn] = []


class ItemPatch(BaseModel):
    category_id: uuid.UUID | None = None
    station_id: uuid.UUID | None = None
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = None
    veg: bool | None = None
    price: int | None = Field(default=None, ge=0)
    tax_rate_bp: int | None = None
    hsn_code: str | None = Field(default=None, pattern=r"^\d{4,8}$")
    prep_minutes: int | None = Field(default=None, ge=0, le=240)
    tags: list[str] | None = None
    allergens: list[str] | None = None
    available_from: time | None = None
    available_to: time | None = None
    sort_order: int | None = None
    active: bool | None = None
    variants: list[VariantIn] | None = None
    modifier_group_ids: list[uuid.UUID] | None = None
    components: list[ComponentIn] | None = None


class ItemOut(ORM):
    id: uuid.UUID
    category_id: uuid.UUID
    station_id: uuid.UUID | None
    kind: str
    name: str
    description: str | None
    veg: bool
    image_url: str | None
    price: int
    effective_price: int
    tax_rate_bp: int
    hsn_code: str | None
    prep_minutes: int
    tags: list[str]
    allergens: list[str]
    available: bool
    stock_blocked: bool
    available_from: time | None
    available_to: time | None
    sort_order: int
    active: bool
    orderable: bool
    unavailable_reason: str | None
    variants: list[VariantOut]
    modifier_groups: list[ModifierGroupOut]
    components: list[ComponentOut]


class AvailabilityIn(BaseModel):
    available: bool


class MenuCategoryOut(CategoryOut):
    items: list[ItemOut]


class PriceRuleIn(BaseModel):
    item_id: uuid.UUID
    variant_id: uuid.UUID | None = None
    label: str = Field(default="", max_length=80)
    channel: Channel | None = None
    days: list[int] | None = None
    start_time: time | None = None
    end_time: time | None = None
    price: int = Field(ge=0)

    @model_validator(mode="after")
    def _rules(self) -> PriceRuleIn:
        if self.days is not None and (not self.days or any(d < 0 or d > 6 for d in self.days)):
            raise ValueError("days must be numbers from 0 (Monday) to 6 (Sunday)")
        if (self.start_time is None) != (self.end_time is None):
            raise ValueError("Set both start_time and end_time, or neither")
        return self


class PriceRuleOut(ORM):
    id: uuid.UUID
    item_id: uuid.UUID
    variant_id: uuid.UUID | None
    label: str
    channel: str | None
    days: list[int] | None
    start_time: time | None
    end_time: time | None
    price: int
    active: bool
