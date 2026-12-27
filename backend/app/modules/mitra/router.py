from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rate_limit import limit
from app.db.session import get_db
from app.modules.mitra.access import MitraDeleter, MitraReader, MitraWriter
from app.modules.mitra.billing_schemas import (
    BillingInvoiceVoidRequest,
    BillingSaleCreateRequest,
    BillingSaleListResponse,
    BillingSaleResponse,
    BillingSaleUpdateRequest,
    ExpenseCreateRequest,
    ExpenseListResponse,
    ExpenseResponse,
    ExpenseUpdateRequest,
    MitraDashboardResponse,
    ProfitSummaryResponse,
)
from app.modules.mitra.constants import MAX_FARM_UNITS_PER_OWNER, FarmUnitType, farm_type_catalog
from app.modules.mitra.feed_schemas import (
    FeedCostResponse,
    FeedFormulaCreate,
    FeedFormulaListResponse,
    FeedFormulaResponse,
    FeedFormulaUpdate,
)
from app.modules.mitra.gst_schemas import (
    GstRateSlabCreate,
    GstRateSlabListResponse,
    GstRateSlabResponse,
    GstRateSlabUpdate,
    UnitBillingSettingsResponse,
    UnitBillingSettingsUpsert,
)
from app.modules.mitra.salary_schemas import (
    FarmSpendResponse,
    PaymentCreate,
    PaymentListResponse,
    PaymentOut,
    PayrollResponse,
    SalaryOut,
    SalaryUpsert,
    WorkerCreate,
    WorkerOut,
    WorkerUpdate,
)
from app.modules.mitra.schemas import (
    BillingCustomerCreateRequest,
    BillingCustomerListResponse,
    BillingCustomerResponse,
    DailyRecordListResponse,
    DailyRecordResponse,
    DailyRecordUpsertRequest,
    FarmCreateRequest,
    FarmCustomerPriorBalanceResponse,
    FarmListResponse,
    FarmResponse,
    FarmTrashListResponse,
    FarmTypeListResponse,
    FarmTypeOption,
    FarmUnitCreateRequest,
    FarmUnitListResponse,
    FarmUnitResponse,
    FarmUnitTrashListResponse,
    FarmUnitUpdateRequest,
    FarmUpdateRequest,
    HatcheryBatchListResponse,
    HatcheryBatchResponse,
    HatcheryBatchUpsertRequest,
    RecordBookResponse,
    ShedCreateRequest,
    UnitBillingInventoryResponse,
)
from app.modules.mitra.service import MitraService

router = APIRouter(prefix='/mitra', tags=['mitra'])

DbDep = Annotated[AsyncSession, Depends(get_db)]


async def get_mitra_service(db: DbDep) -> MitraService:
    return MitraService(db)


MitraS = Annotated[MitraService, Depends(get_mitra_service)]
MitraReadLimit = [Depends(limit('mitra:read'))]
MitraWriteLimit = [Depends(limit('mitra:write'))]
MitraDeleteLimit = [Depends(limit('mitra:delete'))]
MitraExportLimit = [Depends(limit('mitra:export'))]


@router.get('/farm-types', dependencies=MitraReadLimit)
async def list_farm_types(_user: MitraReader) -> FarmTypeListResponse:
    """All farm / shed types for registration UI (static catalog, no DB)."""
    rows = farm_type_catalog()
    items = [
        FarmTypeOption(
            value=FarmUnitType(row['value']),
            supports_daily_records=bool(row['supports_daily_records']),
        )
        for row in rows
    ]
    return FarmTypeListResponse(items=items, max_units_per_owner=MAX_FARM_UNITS_PER_OWNER)


@router.get('/dashboard', dependencies=MitraReadLimit)
async def mitra_dashboard(
    user: MitraReader,
    mitra: MitraS,
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    recent_limit: int = Query(default=20, ge=1, le=100),
) -> MitraDashboardResponse:
    """Owner dashboard: all farms, sales/expense totals, and recent sales feed."""
    return await mitra.owner_dashboard(
        user.user_id, from_date=from_date, to_date=to_date, recent_limit=recent_limit
    )


@router.get('/farms', dependencies=MitraReadLimit)
async def list_farms(user: MitraReader, mitra: MitraS) -> FarmListResponse:
    return await mitra.list_farms(user.user_id)


@router.post('/farms', status_code=201, dependencies=MitraWriteLimit)
async def create_farm(payload: FarmCreateRequest, user: MitraWriter, mitra: MitraS) -> FarmResponse:
    """Create a farm with auto Shed 1."""
    return await mitra.create_farm(user.user_id, payload)


@router.get('/farms/trash', dependencies=MitraReadLimit)
async def list_trashed_farms(user: MitraReader, mitra: MitraS) -> FarmTrashListResponse:
    return await mitra.list_trashed_farms(user.user_id)


@router.get('/farms/{farm_id}', dependencies=MitraReadLimit)
async def get_farm(farm_id: uuid.UUID, user: MitraReader, mitra: MitraS) -> FarmResponse:
    return await mitra.get_farm(user.user_id, farm_id)


@router.patch('/farms/{farm_id}', dependencies=MitraWriteLimit)
async def update_farm(
    farm_id: uuid.UUID, payload: FarmUpdateRequest, user: MitraWriter, mitra: MitraS
) -> FarmResponse:
    return await mitra.update_farm(user.user_id, farm_id, payload)


@router.delete('/farms/{farm_id}', status_code=204, dependencies=MitraDeleteLimit)
async def delete_farm(farm_id: uuid.UUID, user: MitraDeleter, mitra: MitraS) -> Response:
    """Soft-delete farm profile only when it has no sheds (active or trashed)."""
    await mitra.delete_farm(user.user_id, farm_id)
    return Response(status_code=204)


@router.post('/farms/{farm_id}/restore', dependencies=MitraWriteLimit)
async def restore_farm(farm_id: uuid.UUID, user: MitraWriter, mitra: MitraS) -> FarmResponse:
    return await mitra.restore_farm(user.user_id, farm_id)


@router.delete('/farms/{farm_id}/purge', status_code=204, dependencies=MitraDeleteLimit)
async def purge_farm(farm_id: uuid.UUID, user: MitraDeleter, mitra: MitraS) -> Response:
    """Hard-delete a soft-removed empty farm (no sheds)."""
    await mitra.purge_farm(user.user_id, farm_id)
    return Response(status_code=204)


@router.post('/farms/{farm_id}/sheds', status_code=201, dependencies=MitraWriteLimit)
async def add_shed(
    farm_id: uuid.UUID, payload: ShedCreateRequest, user: MitraWriter, mitra: MitraS
) -> FarmUnitResponse:
    """Add a shed under a farm; name is auto-assigned as Shed N."""
    return await mitra.add_shed(user.user_id, farm_id, payload)


@router.get('/units/{unit_id}/feed-formulas', dependencies=MitraReadLimit)
async def list_feed_formulas(
    unit_id: uuid.UUID, user: MitraReader, mitra: MitraS
) -> FeedFormulaListResponse:
    """Feed formulas of one shed, newest effective date first."""
    return await mitra.list_feed_formulas(user.user_id, unit_id)


@router.post('/units/{unit_id}/feed-formulas', status_code=201, dependencies=MitraWriteLimit)
async def create_feed_formula(
    unit_id: uuid.UUID, payload: FeedFormulaCreate, user: MitraWriter, mitra: MitraS
) -> FeedFormulaResponse:
    """Save a shed formula; values, A/B/C/D totals and feed cost per kg are computed on the server."""
    return await mitra.create_feed_formula(user.user_id, unit_id, payload)


@router.patch('/units/{unit_id}/feed-formulas/{formula_id}', dependencies=MitraWriteLimit)
async def update_feed_formula(
    unit_id: uuid.UUID,
    formula_id: uuid.UUID,
    payload: FeedFormulaUpdate,
    user: MitraWriter,
    mitra: MitraS,
) -> FeedFormulaResponse:
    return await mitra.update_feed_formula(user.user_id, unit_id, formula_id, payload)


@router.delete(
    '/units/{unit_id}/feed-formulas/{formula_id}', status_code=204, dependencies=MitraDeleteLimit
)
async def delete_feed_formula(
    unit_id: uuid.UUID, formula_id: uuid.UUID, user: MitraDeleter, mitra: MitraS
) -> Response:
    await mitra.delete_feed_formula(user.user_id, unit_id, formula_id)
    return Response(status_code=204)


@router.get('/units/{unit_id}/feed-cost', dependencies=MitraReadLimit)
async def unit_feed_cost(
    unit_id: uuid.UUID,
    user: MitraReader,
    mitra: MitraS,
    from_date: date = Query(),
    to_date: date | None = Query(default=None),
) -> FeedCostResponse:
    """Shed feed (kg) from the record book x the formula rate in use each day."""
    return await mitra.unit_feed_cost(
        user.user_id, unit_id, from_date=from_date, to_date=to_date or from_date
    )


@router.get('/units', dependencies=MitraReadLimit)
async def list_farm_units(user: MitraReader, mitra: MitraS) -> FarmUnitListResponse:
    return await mitra.list_units(user.user_id)


@router.get('/units/trash', dependencies=MitraReadLimit)
async def list_trashed_farm_units(user: MitraReader, mitra: MitraS) -> FarmUnitTrashListResponse:
    """Soft-deleted units still within the owner restore window."""
    return await mitra.list_trashed_units(user.user_id)


@router.post('/units', status_code=201, dependencies=MitraWriteLimit)
async def create_farm_unit(
    payload: FarmUnitCreateRequest, user: MitraWriter, mitra: MitraS
) -> FarmUnitResponse:
    """Legacy: creates a farm + Shed 1; returns the shed unit."""
    return await mitra.create_unit(user.user_id, payload)


@router.get('/units/{unit_id}', dependencies=MitraReadLimit)
async def get_farm_unit(unit_id: uuid.UUID, user: MitraReader, mitra: MitraS) -> FarmUnitResponse:
    return await mitra.get_unit(user.user_id, unit_id)


@router.patch('/units/{unit_id}', dependencies=MitraWriteLimit)
async def update_farm_unit(
    unit_id: uuid.UUID, payload: FarmUnitUpdateRequest, user: MitraWriter, mitra: MitraS
) -> FarmUnitResponse:
    return await mitra.update_unit(user.user_id, unit_id, payload)


@router.delete('/units/{unit_id}', status_code=204, dependencies=MitraDeleteLimit)
async def delete_farm_unit(unit_id: uuid.UUID, user: MitraDeleter, mitra: MitraS) -> Response:
    await mitra.delete_unit(user.user_id, unit_id)
    return Response(status_code=204)


@router.post('/units/{unit_id}/restore', dependencies=MitraWriteLimit)
async def restore_farm_unit(unit_id: uuid.UUID, user: MitraWriter, mitra: MitraS) -> FarmUnitResponse:
    return await mitra.restore_unit(user.user_id, unit_id)


@router.delete('/units/{unit_id}/purge', status_code=204, dependencies=MitraDeleteLimit)
async def purge_farm_unit(unit_id: uuid.UUID, user: MitraDeleter, mitra: MitraS) -> Response:
    """Hard-delete a trashed unit with no Bill Book history (invoices block purge)."""
    await mitra.purge_unit(user.user_id, unit_id)
    return Response(status_code=204)


@router.get('/farms/{farm_id}/units/{unit_id}/record-book', dependencies=MitraReadLimit)
async def get_farm_shed_record_book(
    farm_id: uuid.UUID,
    unit_id: uuid.UUID,
    user: MitraReader,
    mitra: MitraS,
    include_days: bool = Query(default=True),
    include_weeks: bool = Query(default=True),
    day_from: int = Query(default=1, ge=1, le=714),
    day_to: int = Query(default=7, ge=1, le=714),
) -> RecordBookResponse:
    """Layer record book for one shed (paginate days; week footers optional)."""
    return await mitra.get_record_book(
        user.user_id,
        unit_id,
        farm_id=farm_id,
        include_days=include_days,
        include_weeks=include_weeks,
        day_from=day_from,
        day_to=day_to,
    )


@router.get('/units/{unit_id}/record-book', dependencies=MitraReadLimit)
async def get_shed_record_book(
    unit_id: uuid.UUID,
    user: MitraReader,
    mitra: MitraS,
    include_days: bool = Query(default=True),
    include_weeks: bool = Query(default=True),
    day_from: int = Query(default=1, ge=1, le=714),
    day_to: int = Query(default=7, ge=1, le=714),
) -> RecordBookResponse:
    return await mitra.get_record_book(
        user.user_id,
        unit_id,
        include_days=include_days,
        include_weeks=include_weeks,
        day_from=day_from,
        day_to=day_to,
    )


@router.get('/units/{unit_id}/daily-records', dependencies=MitraReadLimit)
async def list_daily_records(
    unit_id: uuid.UUID,
    user: MitraReader,
    mitra: MitraS,
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    limit: int = Query(default=90, ge=1, le=366),
    offset: int = Query(default=0, ge=0),
) -> DailyRecordListResponse:
    return await mitra.list_daily_records(
        user.user_id, unit_id, from_date=from_date, to_date=to_date, limit=limit, offset=offset
    )


@router.put('/units/{unit_id}/daily-records', dependencies=MitraWriteLimit)
async def upsert_daily_record(
    unit_id: uuid.UUID, payload: DailyRecordUpsertRequest, user: MitraWriter, mitra: MitraS
) -> DailyRecordResponse:
    return await mitra.upsert_daily_record(user.user_id, unit_id, payload)


@router.patch('/units/{unit_id}/daily-records/{record_id}', dependencies=MitraWriteLimit)
async def update_daily_record(
    unit_id: uuid.UUID,
    record_id: uuid.UUID,
    payload: DailyRecordUpsertRequest,
    user: MitraWriter,
    mitra: MitraS,
) -> DailyRecordResponse:
    return await mitra.update_daily_record(user.user_id, unit_id, record_id, payload)


@router.delete(
    '/units/{unit_id}/daily-records/{record_id}',
    status_code=204,
    dependencies=MitraDeleteLimit,
)
async def delete_daily_record(
    unit_id: uuid.UUID, record_id: uuid.UUID, user: MitraDeleter, mitra: MitraS
) -> Response:
    await mitra.delete_daily_record(user.user_id, unit_id, record_id)
    return Response(status_code=204)


@router.get('/units/{unit_id}/hatchery-batches', dependencies=MitraReadLimit)
async def list_hatchery_batches(
    unit_id: uuid.UUID,
    user: MitraReader,
    mitra: MitraS,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> HatcheryBatchListResponse:
    return await mitra.list_hatchery_batches(user.user_id, unit_id, limit=limit, offset=offset)


@router.post(
    '/units/{unit_id}/hatchery-batches',
    status_code=201,
    dependencies=MitraWriteLimit,
)
async def create_hatchery_batch(
    unit_id: uuid.UUID, payload: HatcheryBatchUpsertRequest, user: MitraWriter, mitra: MitraS
) -> HatcheryBatchResponse:
    return await mitra.create_hatchery_batch(user.user_id, unit_id, payload)


@router.patch('/units/{unit_id}/hatchery-batches/{batch_id}', dependencies=MitraWriteLimit)
async def update_hatchery_batch(
    unit_id: uuid.UUID,
    batch_id: uuid.UUID,
    payload: HatcheryBatchUpsertRequest,
    user: MitraWriter,
    mitra: MitraS,
) -> HatcheryBatchResponse:
    return await mitra.update_hatchery_batch(user.user_id, unit_id, batch_id, payload)


@router.delete(
    '/units/{unit_id}/hatchery-batches/{batch_id}',
    status_code=204,
    dependencies=MitraDeleteLimit,
)
async def delete_hatchery_batch(
    unit_id: uuid.UUID, batch_id: uuid.UUID, user: MitraDeleter, mitra: MitraS
) -> Response:
    await mitra.delete_hatchery_batch(user.user_id, unit_id, batch_id)
    return Response(status_code=204)


@router.get('/units/{unit_id}/billing-settings', dependencies=MitraReadLimit)
async def get_billing_settings(
    unit_id: uuid.UUID, user: MitraReader, mitra: MitraS
) -> UnitBillingSettingsResponse:
    return await mitra.get_billing_settings(user.user_id, unit_id)


@router.put('/units/{unit_id}/billing-settings', dependencies=MitraWriteLimit)
async def upsert_billing_settings(
    unit_id: uuid.UUID,
    payload: UnitBillingSettingsUpsert,
    user: MitraWriter,
    mitra: MitraS,
) -> UnitBillingSettingsResponse:
    return await mitra.upsert_billing_settings(user.user_id, unit_id, payload)


@router.get('/gst-rate-slabs', dependencies=MitraReadLimit)
async def list_gst_rate_slabs(
    user: MitraReader,
    mitra: MitraS,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    active_only: bool = Query(default=True),
) -> GstRateSlabListResponse:
    return await mitra.list_gst_slabs(
        user.user_id, limit=limit, offset=offset, active_only=active_only
    )


@router.post('/gst-rate-slabs', status_code=201, dependencies=MitraWriteLimit)
async def create_gst_rate_slab(
    payload: GstRateSlabCreate, user: MitraWriter, mitra: MitraS
) -> GstRateSlabResponse:
    return await mitra.create_gst_slab(user.user_id, payload)


@router.patch('/gst-rate-slabs/{slab_id}', dependencies=MitraWriteLimit)
async def update_gst_rate_slab(
    slab_id: uuid.UUID,
    payload: GstRateSlabUpdate,
    user: MitraWriter,
    mitra: MitraS,
) -> GstRateSlabResponse:
    return await mitra.update_gst_slab(user.user_id, slab_id, payload)


@router.delete('/gst-rate-slabs/{slab_id}', status_code=204, dependencies=MitraDeleteLimit)
async def delete_gst_rate_slab(
    slab_id: uuid.UUID, user: MitraDeleter, mitra: MitraS
) -> Response:
    await mitra.delete_gst_slab(user.user_id, slab_id)
    return Response(status_code=204)


@router.get('/units/{unit_id}/billing', dependencies=MitraReadLimit)
async def list_billing(
    unit_id: uuid.UUID,
    user: MitraReader,
    mitra: MitraS,
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> BillingSaleListResponse:
    return await mitra.list_billing_sales(
        user.user_id, unit_id, from_date=from_date, to_date=to_date, limit=limit, offset=offset
    )


@router.post('/units/{unit_id}/billing', status_code=201, dependencies=MitraWriteLimit)
async def create_billing(
    unit_id: uuid.UUID, payload: BillingSaleCreateRequest, user: MitraWriter, mitra: MitraS
) -> BillingSaleResponse:
    return await mitra.create_billing_sale(user.user_id, unit_id, payload)


@router.get('/units/{unit_id}/billing-inventory', dependencies=MitraReadLimit)
async def get_billing_inventory(
    unit_id: uuid.UUID, user: MitraReader, mitra: MitraS
) -> UnitBillingInventoryResponse:
    return await mitra.get_billing_inventory(user.user_id, unit_id)


@router.get('/billing-customers', dependencies=MitraReadLimit)
async def list_billing_customers(
    user: MitraReader,
    mitra: MitraS,
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=20, ge=1, le=100),
) -> BillingCustomerListResponse:
    return await mitra.list_billing_customers(user.user_id, q=q, limit=limit)


@router.post('/billing-customers', status_code=201, dependencies=MitraWriteLimit)
async def create_billing_customer(
    payload: BillingCustomerCreateRequest, user: MitraWriter, mitra: MitraS
) -> BillingCustomerResponse:
    return await mitra.create_billing_customer(user.user_id, payload)


@router.get('/farms/{farm_id}/billing-customer-prior', dependencies=MitraReadLimit)
async def get_farm_customer_prior_balance(
    farm_id: uuid.UUID,
    user: MitraReader,
    mitra: MitraS,
    customer_id: uuid.UUID = Query(),
) -> FarmCustomerPriorBalanceResponse:
    return await mitra.get_farm_customer_prior_balance(user.user_id, farm_id, customer_id)


@router.post('/units/{unit_id}/billing/void', dependencies=MitraWriteLimit)
async def void_billing_invoice(
    unit_id: uuid.UUID,
    payload: BillingInvoiceVoidRequest,
    user: MitraWriter,
    mitra: MitraS,
) -> BillingSaleListResponse:
    return await mitra.void_billing_invoice(user.user_id, unit_id, payload.invoice_no)


@router.patch('/units/{unit_id}/billing/{sale_id}', dependencies=MitraWriteLimit)
async def update_billing(
    unit_id: uuid.UUID,
    sale_id: uuid.UUID,
    payload: BillingSaleUpdateRequest,
    user: MitraWriter,
    mitra: MitraS,
) -> BillingSaleResponse:
    return await mitra.update_billing_sale(user.user_id, unit_id, sale_id, payload)


@router.delete('/units/{unit_id}/billing/{sale_id}', status_code=204, dependencies=MitraDeleteLimit)
async def delete_billing(
    unit_id: uuid.UUID, sale_id: uuid.UUID, user: MitraDeleter, mitra: MitraS
) -> Response:
    await mitra.delete_billing_sale(user.user_id, unit_id, sale_id)
    return Response(status_code=204)


@router.get('/units/{unit_id}/expenses', dependencies=MitraReadLimit)
async def list_expenses(
    unit_id: uuid.UUID,
    user: MitraReader,
    mitra: MitraS,
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> ExpenseListResponse:
    return await mitra.list_expenses(
        user.user_id, unit_id, from_date=from_date, to_date=to_date, limit=limit, offset=offset
    )


@router.post('/units/{unit_id}/expenses', status_code=201, dependencies=MitraWriteLimit)
async def create_expense(
    unit_id: uuid.UUID, payload: ExpenseCreateRequest, user: MitraWriter, mitra: MitraS
) -> ExpenseResponse:
    return await mitra.create_expense(user.user_id, unit_id, payload)


@router.patch('/units/{unit_id}/expenses/{expense_id}', dependencies=MitraWriteLimit)
async def update_expense(
    unit_id: uuid.UUID,
    expense_id: uuid.UUID,
    payload: ExpenseUpdateRequest,
    user: MitraWriter,
    mitra: MitraS,
) -> ExpenseResponse:
    return await mitra.update_expense(user.user_id, unit_id, expense_id, payload)


@router.delete('/units/{unit_id}/expenses/{expense_id}', status_code=204, dependencies=MitraDeleteLimit)
async def delete_expense(
    unit_id: uuid.UUID, expense_id: uuid.UUID, user: MitraDeleter, mitra: MitraS
) -> Response:
    await mitra.delete_expense(user.user_id, unit_id, expense_id)
    return Response(status_code=204)


@router.get('/units/{unit_id}/profit-summary', dependencies=MitraReadLimit)
async def profit_summary(
    unit_id: uuid.UUID,
    user: MitraReader,
    mitra: MitraS,
    flock_batch_ref: str | None = Query(default=None, max_length=64),
) -> ProfitSummaryResponse:
    return await mitra.profit_summary(user.user_id, unit_id, flock_batch_ref=flock_batch_ref)


@router.get('/units/{unit_id}/export', dependencies=[*MitraReadLimit, *MitraExportLimit])
async def export_unit(
    unit_id: uuid.UUID,
    user: MitraReader,
    mitra: MitraS,
    export_format: str = Query(default='csv', pattern='^(csv|json)$', alias='format'),
    include_daily: bool = Query(default=True),
) -> Response:
    return await mitra.export_unit(
        user.user_id, unit_id, export_format=export_format, include_daily=include_daily
    )


_WORKER = '/farms/{farm_id}/workers/{worker_id}'


@router.get('/farms/{farm_id}/payroll', dependencies=MitraReadLimit)
async def farm_payroll(
    farm_id: uuid.UUID, user: MitraReader, mitra: MitraS, month: str = Query(pattern=r'^\d{4}-\d{2}$')
) -> PayrollResponse:
    """Every worker of the farm with that month's salary, payments and advance still due."""
    return await mitra.payroll(user.user_id, farm_id, month)


@router.post('/farms/{farm_id}/workers', status_code=201, dependencies=MitraWriteLimit)
async def create_worker(
    farm_id: uuid.UUID, payload: WorkerCreate, user: MitraWriter, mitra: MitraS
) -> WorkerOut:
    return await mitra.create_worker(user.user_id, farm_id, payload)


@router.patch(_WORKER, dependencies=MitraWriteLimit)
async def update_worker(
    farm_id: uuid.UUID, worker_id: uuid.UUID, payload: WorkerUpdate, user: MitraWriter, mitra: MitraS
) -> WorkerOut:
    return await mitra.update_worker(user.user_id, farm_id, worker_id, payload)


@router.delete(_WORKER, status_code=204, dependencies=MitraDeleteLimit)
async def delete_worker(
    farm_id: uuid.UUID, worker_id: uuid.UUID, user: MitraDeleter, mitra: MitraS
) -> Response:
    await mitra.delete_worker(user.user_id, farm_id, worker_id)
    return Response(status_code=204)


@router.put(_WORKER + '/salaries/{month}', dependencies=MitraWriteLimit)
async def save_salary(
    farm_id: uuid.UUID,
    worker_id: uuid.UUID,
    month: str,
    payload: SalaryUpsert,
    user: MitraWriter,
    mitra: MitraS,
) -> SalaryOut:
    return await mitra.save_salary(user.user_id, farm_id, worker_id, month, payload)


@router.delete(_WORKER + '/salaries/{month}', status_code=204, dependencies=MitraDeleteLimit)
async def delete_salary(
    farm_id: uuid.UUID, worker_id: uuid.UUID, month: str, user: MitraDeleter, mitra: MitraS
) -> Response:
    await mitra.delete_salary(user.user_id, farm_id, worker_id, month)
    return Response(status_code=204)


@router.get(_WORKER + '/payments', dependencies=MitraReadLimit)
async def list_salary_payments(
    farm_id: uuid.UUID, worker_id: uuid.UUID, user: MitraReader, mitra: MitraS
) -> PaymentListResponse:
    return await mitra.list_payments(user.user_id, farm_id, worker_id)


@router.post(_WORKER + '/payments', status_code=201, dependencies=MitraWriteLimit)
async def add_salary_payment(
    farm_id: uuid.UUID, worker_id: uuid.UUID, payload: PaymentCreate, user: MitraWriter, mitra: MitraS
) -> PaymentOut:
    """Record a salary payment or an advance. No money moves; this is the farm's book."""
    return await mitra.add_payment(user.user_id, farm_id, worker_id, payload)


@router.delete(_WORKER + '/payments/{payment_id}', status_code=204, dependencies=MitraDeleteLimit)
async def delete_salary_payment(
    farm_id: uuid.UUID, worker_id: uuid.UUID, payment_id: uuid.UUID, user: MitraDeleter, mitra: MitraS
) -> Response:
    await mitra.delete_payment(user.user_id, farm_id, worker_id, payment_id)
    return Response(status_code=204)


@router.get('/farms/{farm_id}/spend', dependencies=MitraReadLimit)
async def farm_spend(
    farm_id: uuid.UUID,
    user: MitraReader,
    mitra: MitraS,
    from_date: date = Query(),
    to_date: date = Query(),
) -> FarmSpendResponse:
    """Shed expenses plus salary and advance payments of a farm in a date range."""
    return await mitra.farm_spend(user.user_id, farm_id, from_date=from_date, to_date=to_date)
