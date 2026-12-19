from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.modules.mitra.api_dates import FlexibleDate, OptionalFlexibleDate

MAX_SHEET_LINES = 40


class _Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class SheetLineIn(_Strict):
    """Raw material row (quantity in kg) or medicine row (quantity in gm). Rate is Rs per kg."""

    name: str = Field(min_length=1, max_length=80)
    quantity: Decimal = Field(ge=0, le=Decimal('10000000'))
    rate_inr: Decimal = Field(ge=0, le=Decimal('999999.99'))


def _check(raw: list[SheetLineIn] | None) -> None:
    if raw is not None and not any(line.quantity > 0 for line in raw):
        raise ValueError('enter a quantity for at least one raw material')


class FeedFormulaCreate(_Strict):
    effective_from: FlexibleDate
    name: str | None = Field(default=None, max_length=120)
    raw_materials: list[SheetLineIn] = Field(min_length=1, max_length=MAX_SHEET_LINES)
    medicines: list[SheetLineIn] = Field(default_factory=list, max_length=MAX_SHEET_LINES)

    @model_validator(mode='after')
    def _lines(self) -> FeedFormulaCreate:
        _check(self.raw_materials)
        return self


class FeedFormulaUpdate(_Strict):
    effective_from: OptionalFlexibleDate = None
    name: str | None = Field(default=None, max_length=120)
    raw_materials: list[SheetLineIn] | None = Field(default=None, min_length=1, max_length=MAX_SHEET_LINES)
    medicines: list[SheetLineIn] | None = Field(default=None, max_length=MAX_SHEET_LINES)

    @model_validator(mode='after')
    def _lines(self) -> FeedFormulaUpdate:
        _check(self.raw_materials)
        return self


class SheetLineOut(BaseModel):
    name: str
    quantity: Decimal
    rate_inr: Decimal
    value_inr: Decimal


class FeedFormulaResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    unit_id: uuid.UUID
    effective_from: date
    name: str | None
    raw_materials: list[SheetLineOut]
    medicines: list[SheetLineOut]
    raw_kg: Decimal  # A
    medicine_kg: Decimal  # B
    raw_value_inr: Decimal  # C
    medicine_value_inr: Decimal  # D
    total_kg: Decimal  # A + B
    total_value_inr: Decimal  # C + D
    rate_per_kg_inr: Decimal  # (C + D) / (A + B)
    created_at: datetime
    updated_at: datetime


class FeedFormulaListResponse(BaseModel):
    items: list[FeedFormulaResponse]
    total: int


class FeedCostResponse(BaseModel):
    unit_id: uuid.UUID
    unit_name: str
    from_date: date
    to_date: date
    formula_id: uuid.UUID | None
    formula_effective_from: date | None
    feed_rate_per_kg_inr: Decimal | None
    feed_kg: Decimal
    feed_cost_inr: Decimal
    days_with_feed: int
    days_without_formula: int
