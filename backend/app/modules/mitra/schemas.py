from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator, model_validator

from app.modules.auth.schemas import normalise_indian_mobile
from app.modules.mitra.api_dates import FlexibleDate, OptionalFlexibleDate
from app.modules.mitra.constants import MAX_FARM_UNITS_PER_OWNER, FarmUnitType
from app.modules.mitra.flock_setup import normalize_layer_flock_setup, record_book_start_for_anchor

_PINCODE_RE = re.compile(r'^[1-9][0-9]{5}$')


class _Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


def _validate_layer_flock_fields(
    *,
    farm_type: FarmUnitType,
    birds_placed: int | None,
    hatch_date: date | None,
    grower_purchase_date: date | None,
    pullet_purchase_date: date | None,
    hen_housed_date: date | None,
) -> None:
    if farm_type is not FarmUnitType.LAYER:
        return
    try:
        normalize_layer_flock_setup(
            birds_placed=birds_placed,
            hatch_date=hatch_date,
            grower_purchase_date=grower_purchase_date,
            pullet_purchase_date=pullet_purchase_date,
            hen_housed_date=hen_housed_date,
        )
    except ValueError as exc:
        raise ValueError(str(exc)) from exc


class FarmCreateRequest(_Strict):
    """Create a farm; server also creates Shed 1."""

    name: str = Field(min_length=1, max_length=120)
    farm_type: FarmUnitType
    contact_phone: str
    state: str = Field(min_length=2, max_length=100)
    district: str = Field(min_length=2, max_length=100)
    tehsil: str | None = Field(default=None, max_length=100)
    village_city: str | None = Field(default=None, max_length=100)
    pincode: str | None = None
    address_line1: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=4000)
    hatch_date: OptionalFlexibleDate = None
    grower_purchase_date: OptionalFlexibleDate = None
    pullet_purchase_date: OptionalFlexibleDate = None
    hen_housed_date: OptionalFlexibleDate = None
    birds_placed: int | None = Field(default=None, ge=1)
    proprietor: str | None = Field(default=None, max_length=200)

    @field_validator('contact_phone')
    @classmethod
    def _phone(cls, v: str) -> str:
        return normalise_indian_mobile(v)

    @field_validator('pincode')
    @classmethod
    def _pin(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if not _PINCODE_RE.fullmatch(v):
            raise ValueError('Pincode must be six digits')
        return v

    @model_validator(mode='after')
    def _layer_flock(self) -> FarmCreateRequest:
        _validate_layer_flock_fields(
            farm_type=self.farm_type,
            birds_placed=self.birds_placed,
            hatch_date=self.hatch_date,
            grower_purchase_date=self.grower_purchase_date,
            pullet_purchase_date=self.pullet_purchase_date,
            hen_housed_date=self.hen_housed_date,
        )
        return self


# Backward-compatible alias used by POST /mitra/units
FarmUnitCreateRequest = FarmCreateRequest


class ShedCreateRequest(_Strict):
    """Add a shed under a farm. Name is assigned as Shed N."""

    farm_type: FarmUnitType
    hatch_date: OptionalFlexibleDate = None
    grower_purchase_date: OptionalFlexibleDate = None
    pullet_purchase_date: OptionalFlexibleDate = None
    hen_housed_date: OptionalFlexibleDate = None
    birds_placed: int | None = Field(default=None, ge=1)
    proprietor: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=4000)

    @model_validator(mode='after')
    def _layer_flock(self) -> ShedCreateRequest:
        _validate_layer_flock_fields(
            farm_type=self.farm_type,
            birds_placed=self.birds_placed,
            hatch_date=self.hatch_date,
            grower_purchase_date=self.grower_purchase_date,
            pullet_purchase_date=self.pullet_purchase_date,
            hen_housed_date=self.hen_housed_date,
        )
        return self


class FarmUpdateRequest(_Strict):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    contact_phone: str | None = None
    state: str | None = Field(default=None, min_length=2, max_length=100)
    district: str | None = Field(default=None, min_length=2, max_length=100)
    tehsil: str | None = Field(default=None, max_length=100)
    village_city: str | None = Field(default=None, max_length=100)
    pincode: str | None = None
    address_line1: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=4000)

    @field_validator('contact_phone')
    @classmethod
    def _phone(cls, v: str | None) -> str | None:
        return normalise_indian_mobile(v) if v is not None else None

    @field_validator('pincode')
    @classmethod
    def _pin(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if not _PINCODE_RE.fullmatch(v):
            raise ValueError('Pincode must be six digits')
        return v


class FarmUnitUpdateRequest(_Strict):
    """Shed update — name is not editable (server-assigned Shed N)."""

    contact_phone: str | None = None
    state: str | None = Field(default=None, min_length=2, max_length=100)
    district: str | None = Field(default=None, min_length=2, max_length=100)
    tehsil: str | None = Field(default=None, max_length=100)
    village_city: str | None = Field(default=None, max_length=100)
    pincode: str | None = None
    address_line1: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=4000)
    hatch_date: OptionalFlexibleDate = None
    chicks_received: int | None = Field(default=None, ge=0)
    transport_mortality: int | None = Field(default=None, ge=0)
    birds_placed: int | None = Field(default=None, ge=0)
    proprietor: str | None = Field(default=None, max_length=200)

    @field_validator('contact_phone')
    @classmethod
    def _phone(cls, v: str | None) -> str | None:
        return normalise_indian_mobile(v) if v is not None else None

    @field_validator('pincode')
    @classmethod
    def _pin(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if not _PINCODE_RE.fullmatch(v):
            raise ValueError('Pincode must be six digits')
        return v


class FarmUnitResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    farm_id: uuid.UUID
    name: str
    farm_type: FarmUnitType
    contact_phone: str
    state: str
    district: str
    tehsil: str | None
    village_city: str | None
    pincode: str | None
    address_line1: str | None
    notes: str | None
    hatch_date: date | None
    grower_purchase_date: date | None = None
    pullet_purchase_date: date | None = None
    hen_housed_date: date | None = None
    flock_entry_anchor: str | None = None
    chicks_received: int | None = None
    transport_mortality: int = 0
    birds_placed: int | None
    proprietor: str | None
    live_birds: int | None = None
    created_at: datetime
    updated_at: datetime

    @computed_field  # type: ignore[prop-decorator]
    @property
    def record_book_start_age_day(self) -> int:
        return record_book_start_for_anchor(self.flock_entry_anchor)


class RecordBookWeekFooter(BaseModel):
    ending_flock: int
    total_mortality: int
    total_culls: int = 0
    total_feed_kg: float
    avg_feed_per_bird_g: float
    total_egg_numbers: int
    avg_lay_percent: float
    hhp_percent: float
    ecm: float
    cumulative_mortality: int = 0
    cumulative_culls: int = 0
    hhe_percent: float | None = None
    actual_prod_percent: float | None = None
    std_feed_g: float
    std_bwt_g: float
    std_prod_percent: float


class UnitBillingInventoryResponse(BaseModel):
    unit_id: uuid.UUID
    culls_stock: int = 0
    eggs_available: int = 0


class BillingCustomerResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    customer_code: str
    name: str
    contact_phone: str | None = None
    address: str | None = None
    email: str | None = None


class FarmCustomerPriorItem(BaseModel):
    invoice_no: str
    unit_id: uuid.UUID
    sale_date: date
    balance_inr: Decimal


class FarmCustomerPriorBalanceResponse(BaseModel):
    farm_id: uuid.UUID
    customer_id: uuid.UUID
    customer_code: str
    total_inr: Decimal
    items: list[FarmCustomerPriorItem]


class BillingCustomerCreateRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)
    contact_phone: str | None = Field(default=None, max_length=20)
    address: str | None = Field(default=None, max_length=500)
    email: str | None = Field(default=None, max_length=254)


class BillingCustomerListResponse(BaseModel):
    items: list[BillingCustomerResponse]
    total: int


class RecordBookWeekBlock(BaseModel):
    week_no: int
    label: str
    phase_id: str
    day_from: int
    day_to: int
    footer: RecordBookWeekFooter


class RecordBookDayRow(BaseModel):
    record_date: str
    age_days: int
    week_no: int
    phase_id: str
    opening_birds: int
    mortality: int
    closing_birds: int
    feed_kg: float | None = None
    feed_g_per_bird: float | None = None
    egg_numbers: int | None = None
    egg_trays: float | None = None
    lay_percent: float | None = None
    record_id: str | None = None
    filled: bool
    remarks: str | None = None
    culls_removed: int | None = None
    good_eggs: int | None = None
    broken_eggs: int | None = None
    operations_vaccination: str | None = None
    medication: str | None = None


class RecordBookResponse(BaseModel):
    farm_id: str
    farm_name: str
    unit_id: str
    shed_name: str
    farm_type: str
    hatch_date: str | None
    grower_purchase_date: str | None = None
    pullet_purchase_date: str | None = None
    hen_housed_date: str | None = None
    flock_entry_anchor: str | None = None
    record_book_start_age_day: int = 1
    cycle_days: int
    cycle_weeks: int
    chicks_received: int | None
    transport_mortality: int
    hen_housed: int
    proprietor: str | None
    live_birds: int
    slice_day_from: int | None = None
    slice_day_to: int | None = None
    days: list[RecordBookDayRow]
    weeks: list[RecordBookWeekBlock]


class FarmUnitListResponse(BaseModel):
    items: list[FarmUnitResponse]
    total: int
    max_units: int


class FarmResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    contact_phone: str
    state: str
    district: str
    tehsil: str | None
    village_city: str | None
    pincode: str | None
    address_line1: str | None
    notes: str | None
    created_at: datetime
    updated_at: datetime
    sheds: list[FarmUnitResponse] = Field(default_factory=list)
    shed_count: int = 0


class FarmListResponse(BaseModel):
    items: list[FarmResponse]
    total: int
    max_units: int


class FarmUnitTrashItem(FarmUnitResponse):
    farm_name: str | None = None
    deleted_at: datetime
    restore_until: datetime


class FarmUnitTrashListResponse(BaseModel):
    items: list[FarmUnitTrashItem]
    restore_days: int


class FarmTrashItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    state: str
    district: str
    village_city: str | None
    deleted_at: datetime
    restore_until: datetime


class FarmTrashListResponse(BaseModel):
    items: list[FarmTrashItem]
    restore_days: int


class FarmTypeOption(BaseModel):
    value: FarmUnitType
    supports_daily_records: bool


class FarmTypeListResponse(BaseModel):
    items: list[FarmTypeOption]
    max_units_per_owner: int = MAX_FARM_UNITS_PER_OWNER


class DailyRecordUpsertRequest(_Strict):
    record_date: FlexibleDate
    data: dict[str, Any]


class DailyRecordResponse(BaseModel):
    id: uuid.UUID
    unit_id: uuid.UUID
    record_date: date
    data: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class DailyRecordListResponse(BaseModel):
    items: list[DailyRecordResponse]
    total: int
    limit: int
    offset: int


class HatcheryBatchUpsertRequest(_Strict):
    batch_code: str | None = Field(default=None, min_length=1, max_length=64)
    data: dict[str, Any]


class HatcheryBatchResponse(BaseModel):
    id: uuid.UUID
    unit_id: uuid.UUID
    batch_code: str
    data: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class HatcheryBatchListResponse(BaseModel):
    items: list[HatcheryBatchResponse]
    total: int
    limit: int
    offset: int
