from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import BigInteger, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, created_col, outlet_fk, uuid_pk

Qty = Numeric(14, 3)
Cost = Numeric(14, 4)


class Supplier(Base):
    __tablename__ = "suppliers"

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    name: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str | None] = mapped_column(String(20))
    notes: Mapped[str | None] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(default=True)


class Ingredient(Base):
    """A raw ingredient is stocked. A prepared one (a gravy, a dough) is made from others and is
    never stocked itself: dishes that use it are expanded into its raw parts."""

    __tablename__ = "ingredients"

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    name: Mapped[str] = mapped_column(String(120))
    unit: Mapped[str] = mapped_column(String(8))  # g, ml, pc
    kind: Mapped[str] = mapped_column(String(8), default="raw")  # raw or prepared
    stock: Mapped[Decimal] = mapped_column(Qty, default=Decimal(0))
    low_threshold: Mapped[Decimal] = mapped_column(Qty, default=Decimal(0))
    unit_cost: Mapped[Decimal] = mapped_column(Cost, default=Decimal(0))  # paise per unit
    yield_qty: Mapped[Decimal] = mapped_column(Qty, default=Decimal(1))  # prepared only
    supplier_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("suppliers.id", ondelete="SET NULL")
    )
    active: Mapped[bool] = mapped_column(default=True)


class RecipeLine(Base):
    """One ingredient in a dish (owner_type item) or in a prepared ingredient (ingredient)."""

    __tablename__ = "recipe_lines"
    __table_args__ = (Index("ix_recipe_lines_owner", "owner_type", "owner_id"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    owner_type: Mapped[str] = mapped_column(String(10))
    owner_id: Mapped[uuid.UUID]
    variant_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("item_variants.id", ondelete="CASCADE")
    )
    ingredient_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ingredients.id", ondelete="CASCADE"), index=True
    )
    quantity: Mapped[Decimal] = mapped_column(Qty)


class StockMovement(Base):
    """Every change to stock. Rows are never edited or deleted."""

    __tablename__ = "stock_movements"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    ingredient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ingredients.id"), index=True)
    delta: Mapped[Decimal] = mapped_column(Qty)
    balance_after: Mapped[Decimal] = mapped_column(Qty)
    reason: Mapped[str] = mapped_column(String(14))
    ref_type: Mapped[str | None] = mapped_column(String(12))
    ref_id: Mapped[str | None] = mapped_column(String(40))
    unit_cost: Mapped[Decimal | None] = mapped_column(Cost)
    note: Mapped[str | None] = mapped_column(String(200))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = created_col()


class ItemDeduction(Base):
    """Remembers what was taken from stock for an order item, so a cancel can give it back."""

    __tablename__ = "item_deductions"

    order_item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("order_items.id", ondelete="CASCADE"), primary_key=True
    )
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    lines: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = created_col()


class Purchase(Base):
    __tablename__ = "purchases"

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    supplier_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("suppliers.id", ondelete="SET NULL")
    )
    invoice_no: Mapped[str | None] = mapped_column(String(40))
    received_on: Mapped[date]
    total: Mapped[int] = mapped_column(Integer, default=0)  # paise
    note: Mapped[str | None] = mapped_column(String(200))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = created_col()


class PurchaseLine(Base):
    __tablename__ = "purchase_lines"

    id: Mapped[uuid.UUID] = uuid_pk()
    purchase_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("purchases.id", ondelete="CASCADE"), index=True
    )
    ingredient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ingredients.id"))
    quantity: Mapped[Decimal] = mapped_column(Qty)
    cost: Mapped[int] = mapped_column(Integer)  # paise for the whole line


class StockCount(Base):
    __tablename__ = "stock_counts"

    id: Mapped[uuid.UUID] = uuid_pk()
    outlet_id: Mapped[uuid.UUID] = outlet_fk()
    note: Mapped[str | None] = mapped_column(String(200))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = created_col()


class StockCountLine(Base):
    __tablename__ = "stock_count_lines"

    id: Mapped[uuid.UUID] = uuid_pk()
    count_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("stock_counts.id", ondelete="CASCADE"), index=True
    )
    ingredient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ingredients.id"))
    expected: Mapped[Decimal] = mapped_column(Qty)
    counted: Mapped[Decimal] = mapped_column(Qty)
