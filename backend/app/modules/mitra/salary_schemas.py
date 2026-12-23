from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.mitra.api_dates import FlexibleDate, OptionalFlexibleDate
from app.modules.mitra.billing_schemas import ExpenseResponse

PaymentMode = Literal['cash', 'upi', 'bank', 'cheque']
_MAX = Decimal('10000000')


class _Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class WorkerCreate(_Strict):
    name: str = Field(min_length=1, max_length=120)
    phone: str | None = Field(default=None, pattern=r'^([6-9][0-9]{9})?$')
    role: str | None = Field(default=None, max_length=80)
    unit_id: uuid.UUID | None = None
    monthly_salary: Decimal = Field(gt=0, le=_MAX, decimal_places=2)
    join_date: FlexibleDate
    left_date: OptionalFlexibleDate = None


class WorkerUpdate(_Strict):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    phone: str | None = Field(default=None, pattern=r'^([6-9][0-9]{9})?$')
    role: str | None = Field(default=None, max_length=80)
    unit_id: uuid.UUID | None = None
    monthly_salary: Decimal | None = Field(default=None, gt=0, le=_MAX, decimal_places=2)
    join_date: OptionalFlexibleDate = None
    left_date: OptionalFlexibleDate = None


class SalaryUpsert(_Strict):
    base_salary: Decimal | None = Field(default=None, gt=0, le=_MAX, decimal_places=2)
    days_paid: Decimal | None = Field(default=None, ge=0, le=31, decimal_places=1)
    bonus_inr: Decimal = Field(default=Decimal('0'), ge=0, le=_MAX, decimal_places=2)
    deduction_inr: Decimal = Field(default=Decimal('0'), ge=0, le=_MAX, decimal_places=2)
    advance_deducted_inr: Decimal = Field(default=Decimal('0'), ge=0, le=_MAX, decimal_places=2)
    note: str | None = Field(default=None, max_length=500)


class PaymentCreate(_Strict):
    kind: Literal['advance', 'salary']
    month: str | None = Field(default=None, pattern=r'^\d{4}-(0[1-9]|1[0-2])$')
    amount_inr: Decimal = Field(gt=0, le=_MAX, decimal_places=2)
    paid_on: FlexibleDate
    mode: PaymentMode = 'cash'
    reference: str | None = Field(default=None, max_length=80)
    note: str | None = Field(default=None, max_length=500)


class WorkerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    farm_id: uuid.UUID
    unit_id: uuid.UUID | None
    unit_name: str | None = None
    name: str
    phone: str | None
    role: str | None
    monthly_salary: Decimal
    join_date: date
    left_date: date | None


class PaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    worker_id: uuid.UUID
    month: str | None = None  # salary month; null for an advance
    amount_inr: Decimal
    paid_on: date
    mode: str
    reference: str | None
    note: str | None


class PaymentListResponse(BaseModel):
    items: list[PaymentOut]


class SalaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    month: date
    base_salary: Decimal
    days_paid: Decimal
    earned_inr: Decimal
    bonus_inr: Decimal
    deduction_inr: Decimal
    advance_deducted_inr: Decimal
    net_payable_inr: Decimal
    note: str | None
    paid_inr: Decimal = Decimal('0')
    balance_inr: Decimal = Decimal('0')
    status: Literal['unpaid', 'partial', 'paid'] = 'unpaid'


class PayrollRow(BaseModel):
    worker: WorkerOut
    salary: SalaryOut | None
    payable_days: int  # days employed in this month (0 = not employed)
    advance_outstanding_inr: Decimal


class PayrollResponse(BaseModel):
    month: str
    days_in_month: int
    rows: list[PayrollRow]
    total_net_inr: Decimal
    total_paid_inr: Decimal
    total_balance_inr: Decimal
    total_advance_outstanding_inr: Decimal


class FarmExpenseItem(ExpenseResponse):
    unit_name: str
    editable: bool  # false when the shed is in the trash


class CategoryTotal(BaseModel):
    category: str
    amount_inr: Decimal


class FarmSpendResponse(BaseModel):
    """Everything spent on a farm in a date range."""

    from_date: date
    to_date: date
    expenses: list[FarmExpenseItem]
    by_category: list[CategoryTotal]
    expenses_total_inr: Decimal
    expenses_unpaid_inr: Decimal
    salary_paid_inr: Decimal
    advance_paid_inr: Decimal
    total_inr: Decimal  # expenses + salary paid + advances paid
