from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

import structlog
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.db.models.mitra import MitraDailyRecord, MitraFarm, MitraFarmUnit, MitraHatcheryBatch
from app.modules.mitra.audit import write_mitra_audit
from app.modules.mitra.billing_service import MitraBillingMixin
from app.modules.mitra.constants import (
    DAILY_RECORD_TYPES,
    MAX_FARM_UNITS_PER_OWNER,
    MITRA_UNIT_RESTORE_DAYS,
    FarmUnitType,
)
from app.modules.mitra.export_cache import drop_export_cache
from app.modules.mitra.feed_service import MitraFeedMixin
from app.modules.mitra.flock_setup import (
    apply_normalized_flock_to_unit,
    assert_daily_record_date_allowed,
    normalize_layer_flock_setup,
)
from app.modules.mitra.gst_service import MitraGstMixin
from app.modules.mitra.inventory_service import MitraInventoryMixin
from app.modules.mitra.record_book import (
    RECORD_BOOK_MAX_DAY_SPAN,
    build_record_book,
    compute_live_birds,
)
from app.modules.mitra.record_schemas import validate_daily_data, validate_hatchery_batch
from app.modules.mitra.repository import MitraRepository
from app.modules.mitra.salary_service import MitraSalaryMixin
from app.modules.mitra.schemas import (
    DailyRecordListResponse,
    DailyRecordResponse,
    DailyRecordUpsertRequest,
    FarmCreateRequest,
    FarmListResponse,
    FarmResponse,
    FarmTrashItem,
    FarmTrashListResponse,
    FarmUnitCreateRequest,
    FarmUnitListResponse,
    FarmUnitResponse,
    FarmUnitTrashItem,
    FarmUnitTrashListResponse,
    FarmUnitUpdateRequest,
    FarmUpdateRequest,
    HatcheryBatchListResponse,
    HatcheryBatchResponse,
    HatcheryBatchUpsertRequest,
    RecordBookResponse,
    ShedCreateRequest,
)
from app.modules.platform_billing.limits import count_owner_farms, owner_farm_limit

log = structlog.get_logger()


def _record_validation_error(exc: ValidationError, *, hatchery: bool = False) -> AppError:
    msg = 'Invalid hatchery batch fields' if hatchery else 'Invalid record fields for this farm type'
    return AppError(msg, code='mitra_record_invalid', details=exc.errors())


class MitraService(MitraBillingMixin, MitraInventoryMixin, MitraGstMixin, MitraFeedMixin, MitraSalaryMixin):
    def __init__(self, db: AsyncSession) -> None:
        self._db = db
        self._repo = MitraRepository(db)

    def _farm_response(
        self,
        farm: MitraFarm,
        sheds: list[MitraFarmUnit],
        daily_by_unit: dict[uuid.UUID, list[MitraDailyRecord]] | None = None,
    ) -> FarmResponse:
        shed_items: list[FarmUnitResponse] = []
        for unit in sheds:
            base = FarmUnitResponse.model_validate(unit)
            if daily_by_unit is not None:
                live = compute_live_birds(unit, daily_by_unit.get(unit.id, []))
                base = base.model_copy(update={'live_birds': live})
            shed_items.append(base)
        base = FarmResponse.model_validate(farm)
        return base.model_copy(update={'sheds': shed_items, 'shed_count': len(shed_items)})

    async def list_farms(self, owner_user_id: uuid.UUID) -> FarmListResponse:
        farms = await self._repo.list_farms(owner_user_id)
        items: list[FarmResponse] = []
        for farm in farms:
            sheds = await self._repo.list_units_for_farm(farm.id)
            daily_by_unit = await self._repo.list_daily_records_for_units([s.id for s in sheds])
            items.append(self._farm_response(farm, sheds, daily_by_unit))
        return FarmListResponse(items=items, total=len(items), max_units=MAX_FARM_UNITS_PER_OWNER)

    async def get_farm(self, owner_user_id: uuid.UUID, farm_id: uuid.UUID) -> FarmResponse:
        farm = await self._require_farm(owner_user_id, farm_id)
        sheds = await self._repo.list_units_for_farm(farm.id)
        daily_by_unit = await self._repo.list_daily_records_for_units([s.id for s in sheds])
        return self._farm_response(farm, sheds, daily_by_unit)

    async def create_farm(self, owner_user_id: uuid.UUID, payload: FarmCreateRequest) -> FarmResponse:
        unit = await self.create_unit(owner_user_id, payload)
        farm = await self._require_farm(owner_user_id, unit.farm_id)
        sheds = await self._repo.list_units_for_farm(farm.id)
        return self._farm_response(farm, sheds)

    async def update_farm(
        self, owner_user_id: uuid.UUID, farm_id: uuid.UUID, payload: FarmUpdateRequest
    ) -> FarmResponse:
        farm = await self._require_farm(owner_user_id, farm_id)
        data = payload.model_dump(exclude_unset=True)
        if data:
            for key, value in data.items():
                setattr(farm, key, value)
            await self._db.flush()
            await self._db.commit()
            await self._db.refresh(farm)
            log.info(
                'mitra_farm_updated',
                user_id=str(owner_user_id),
                farm_id=str(farm_id),
                fields=sorted(data),
            )
        sheds = await self._repo.list_units_for_farm(farm.id)
        return self._farm_response(farm, sheds)

    async def delete_farm(self, owner_user_id: uuid.UUID, farm_id: uuid.UUID) -> None:
        farm = await self._require_farm(owner_user_id, farm_id)
        shed_rows = await self._repo.count_units_for_farm(farm.id, include_trashed=True)
        if shed_rows > 0:
            raise ConflictError(
                'Trash or permanently remove every shed on this farm before deleting the farm',
                code='mitra_farm_has_sheds',
            )
        await self._repo.soft_delete_farm(farm)
        await self._db.commit()
        log.info('mitra_farm_deleted', user_id=str(owner_user_id), farm_id=str(farm_id))

    def _require_layer_rollout(self, farm_type: FarmUnitType) -> None:
        if farm_type in (FarmUnitType.LAYER, FarmUnitType.HATCHERY):
            return
        raise ConflictError(
            'Only layer farms and sheds can be registered right now',
            code='mitra_farm_type_not_enabled',
        )

    def _layer_flock_from_shed_payload(self, payload: ShedCreateRequest):
        return normalize_layer_flock_setup(
            birds_placed=payload.birds_placed,
            hatch_date=payload.hatch_date,
            grower_purchase_date=payload.grower_purchase_date,
            pullet_purchase_date=payload.pullet_purchase_date,
            hen_housed_date=payload.hen_housed_date,
        )

    def _layer_flock_from_farm_payload(self, payload: FarmUnitCreateRequest):
        return normalize_layer_flock_setup(
            birds_placed=payload.birds_placed,
            hatch_date=payload.hatch_date,
            grower_purchase_date=payload.grower_purchase_date,
            pullet_purchase_date=payload.pullet_purchase_date,
            hen_housed_date=payload.hen_housed_date,
        )

    async def add_shed(
        self, owner_user_id: uuid.UUID, farm_id: uuid.UUID, payload: ShedCreateRequest
    ) -> FarmUnitResponse:
        self._require_layer_rollout(payload.farm_type)
        farm = await self._require_farm(owner_user_id, farm_id)
        await self._repo.lock_owner_unit_cap(owner_user_id)
        count = await self._repo.count_active_units(owner_user_id)
        if count >= MAX_FARM_UNITS_PER_OWNER:
            raise ConflictError(
                f'You can register at most {MAX_FARM_UNITS_PER_OWNER} farms or sheds',
                code='mitra_unit_cap',
            )
        shed_n = await self._repo.next_shed_number(farm.id)
        unit = MitraFarmUnit(
            owner_user_id=owner_user_id,
            farm_id=farm.id,
            name=f'Shed {shed_n}',
            farm_type=payload.farm_type.value,
            contact_phone=farm.contact_phone,
            state=farm.state,
            district=farm.district,
            tehsil=farm.tehsil,
            village_city=farm.village_city,
            pincode=farm.pincode,
            address_line1=farm.address_line1,
            notes=payload.notes,
            proprietor=payload.proprietor,
        )
        if payload.farm_type is FarmUnitType.LAYER:
            apply_normalized_flock_to_unit(unit, self._layer_flock_from_shed_payload(payload))
        else:
            unit.hatch_date = payload.hatch_date
            unit.birds_placed = payload.birds_placed
        await self._repo.add_unit(unit)
        await self._db.commit()
        await self._db.refresh(unit)
        log.info(
            'mitra_shed_created',
            user_id=str(owner_user_id),
            farm_id=str(farm.id),
            unit_id=str(unit.id),
            name=unit.name,
            farm_type=unit.farm_type,
        )
        return FarmUnitResponse.model_validate(unit)

    async def list_units(self, owner_user_id: uuid.UUID) -> FarmUnitListResponse:
        units = await self._repo.list_units(owner_user_id)
        return FarmUnitListResponse(
            items=[FarmUnitResponse.model_validate(u) for u in units],
            total=len(units),
            max_units=MAX_FARM_UNITS_PER_OWNER,
        )

    async def create_unit(self, owner_user_id: uuid.UUID, payload: FarmUnitCreateRequest) -> FarmUnitResponse:
        """Create a farm + Shed 1 (legacy POST /mitra/units)."""
        self._require_layer_rollout(payload.farm_type)
        await self._repo.lock_owner_unit_cap(owner_user_id)
        count = await self._repo.count_active_units(owner_user_id)
        if count >= MAX_FARM_UNITS_PER_OWNER:
            raise ConflictError(
                f'You can register at most {MAX_FARM_UNITS_PER_OWNER} farms or sheds',
                code='mitra_unit_cap',
            )
        farm_limit = await owner_farm_limit(self._db, owner_user_id)
        if farm_limit is not None and await count_owner_farms(self._db, owner_user_id) >= farm_limit:
            raise ConflictError(
                f'Your plan allows {farm_limit} farm{"" if farm_limit == 1 else "s"}. '
                'Upgrade your plan to add more.',
                code='mitra_farm_limit',
            )
        farm = MitraFarm(
            owner_user_id=owner_user_id,
            name=payload.name,
            contact_phone=payload.contact_phone,
            state=payload.state,
            district=payload.district,
            tehsil=payload.tehsil,
            village_city=payload.village_city,
            pincode=payload.pincode,
            address_line1=payload.address_line1,
            notes=payload.notes,
        )
        await self._repo.add_farm(farm)
        unit = MitraFarmUnit(
            owner_user_id=owner_user_id,
            farm_id=farm.id,
            name='Shed 1',
            farm_type=payload.farm_type.value,
            contact_phone=payload.contact_phone,
            state=payload.state,
            district=payload.district,
            tehsil=payload.tehsil,
            village_city=payload.village_city,
            pincode=payload.pincode,
            address_line1=payload.address_line1,
            notes=payload.notes,
            proprietor=payload.proprietor,
        )
        if payload.farm_type is FarmUnitType.LAYER:
            apply_normalized_flock_to_unit(unit, self._layer_flock_from_farm_payload(payload))
        else:
            unit.hatch_date = payload.hatch_date
            unit.birds_placed = payload.birds_placed
        await self._repo.add_unit(unit)
        await self._db.commit()
        await self._db.refresh(unit)
        log.info(
            'mitra_unit_created',
            user_id=str(owner_user_id),
            farm_id=str(farm.id),
            unit_id=str(unit.id),
            farm_type=unit.farm_type,
        )
        return FarmUnitResponse.model_validate(unit)

    async def get_unit(self, owner_user_id: uuid.UUID, unit_id: uuid.UUID) -> FarmUnitResponse:
        unit = await self._require_unit(owner_user_id, unit_id)
        return FarmUnitResponse.model_validate(unit)

    async def update_unit(
        self, owner_user_id: uuid.UUID, unit_id: uuid.UUID, payload: FarmUnitUpdateRequest
    ) -> FarmUnitResponse:
        unit = await self._require_unit(owner_user_id, unit_id)
        data = payload.model_dump(exclude_unset=True)
        data.pop('name', None)  # Shed names are server-assigned
        if not data:
            return FarmUnitResponse.model_validate(unit)
        for key, value in data.items():
            setattr(unit, key, value)
        transport = int(unit.transport_mortality or 0)
        if 'chicks_received' in data or 'transport_mortality' in data:
            if unit.chicks_received is not None:
                unit.birds_placed = max(0, int(unit.chicks_received) - transport)
        elif 'birds_placed' in data and unit.birds_placed is not None:
            unit.chicks_received = int(unit.birds_placed) + transport
        await self._db.flush()
        await self._db.commit()
        await self._db.refresh(unit)
        log.info('mitra_unit_updated', user_id=str(owner_user_id), unit_id=str(unit_id), fields=sorted(data))
        daily = await self._repo.list_all_daily_records_for_unit(unit.id)
        base = FarmUnitResponse.model_validate(unit)
        return base.model_copy(update={'live_birds': compute_live_birds(unit, daily)})

    async def get_record_book(
        self,
        owner_user_id: uuid.UUID,
        unit_id: uuid.UUID,
        *,
        farm_id: uuid.UUID | None = None,
        include_days: bool = True,
        include_weeks: bool = True,
        day_from: int = 1,
        day_to: int = 714,
    ) -> RecordBookResponse:
        unit = await self._require_unit_or_trashed(owner_user_id, unit_id)
        if farm_id is not None and unit.farm_id != farm_id:
            raise NotFoundError('Farm not found', code='mitra_farm_not_found')
        farm = await self._require_farm(owner_user_id, unit.farm_id)
        if include_days:
            if day_from < 1 or day_to > 714:
                raise AppError('Day range must stay within the 714-day cycle', code='mitra_record_book_range')
            if day_from > day_to:
                raise AppError('day_from must not be after day_to', code='mitra_record_book_range')
            span = day_to - day_from + 1
            if span > RECORD_BOOK_MAX_DAY_SPAN:
                raise AppError(
                    f'At most {RECORD_BOOK_MAX_DAY_SPAN} days per request — paginate by week or day range',
                    code='mitra_record_book_range',
                )
        daily = await self._repo.list_all_daily_records_for_unit(unit.id)
        payload = build_record_book(
            farm_id=farm.id,
            farm_name=farm.name,
            unit=unit,
            daily_rows=daily,
            include_days=include_days,
            include_weeks=include_weeks,
            day_from=day_from,
            day_to=day_to,
        )
        return RecordBookResponse.model_validate(payload)

    async def delete_unit(self, owner_user_id: uuid.UUID, unit_id: uuid.UUID) -> None:
        unit = await self._require_unit(owner_user_id, unit_id)
        await self._repo.soft_delete_unit(unit)
        await write_mitra_audit(
            self._db,
            owner_user_id,
            'mitra.unit.archived',
            target_type='mitra_farm_unit',
            target_id=str(unit.id),
            details={'farm_id': str(unit.farm_id), 'name': unit.name},
        )
        await self._db.commit()
        await drop_export_cache(owner_user_id, unit.id)
        log.info('mitra_unit_deleted', user_id=str(owner_user_id), unit_id=str(unit_id))

    async def list_trashed_units(self, owner_user_id: uuid.UUID) -> FarmUnitTrashListResponse:
        cutoff = datetime.now(UTC) - timedelta(days=MITRA_UNIT_RESTORE_DAYS)
        rows = await self._repo.list_trashed_units(owner_user_id, not_older_than=cutoff)
        items: list[FarmUnitTrashItem] = []
        for unit in rows:
            deleted = unit.deleted_at
            assert deleted is not None
            if deleted.tzinfo is None:
                deleted = deleted.replace(tzinfo=UTC)
            restore_until = deleted + timedelta(days=MITRA_UNIT_RESTORE_DAYS)
            base = FarmUnitResponse.model_validate(unit)
            farm_row = await self._repo.get_farm_row(owner_user_id, unit.farm_id)
            farm_name = farm_row.name if farm_row is not None else None
            items.append(
                FarmUnitTrashItem(
                    **base.model_dump(),
                    farm_name=farm_name,
                    deleted_at=deleted,
                    restore_until=restore_until,
                )
            )
        return FarmUnitTrashListResponse(items=items, restore_days=MITRA_UNIT_RESTORE_DAYS)

    async def list_trashed_farms(self, owner_user_id: uuid.UUID) -> FarmTrashListResponse:
        cutoff = datetime.now(UTC) - timedelta(days=MITRA_UNIT_RESTORE_DAYS)
        rows = await self._repo.list_trashed_farms(owner_user_id, not_older_than=cutoff)
        items: list[FarmTrashItem] = []
        for farm in rows:
            deleted = farm.deleted_at
            assert deleted is not None
            if deleted.tzinfo is None:
                deleted = deleted.replace(tzinfo=UTC)
            restore_until = deleted + timedelta(days=MITRA_UNIT_RESTORE_DAYS)
            items.append(
                FarmTrashItem(
                    id=farm.id,
                    name=farm.name,
                    state=farm.state,
                    district=farm.district,
                    village_city=farm.village_city,
                    deleted_at=deleted,
                    restore_until=restore_until,
                )
            )
        return FarmTrashListResponse(items=items, restore_days=MITRA_UNIT_RESTORE_DAYS)

    async def restore_farm(self, owner_user_id: uuid.UUID, farm_id: uuid.UUID) -> FarmResponse:
        farm = await self._repo.get_trashed_farm(owner_user_id, farm_id)
        if farm is None:
            raise NotFoundError('Farm not found', code='mitra_farm_not_found')
        deleted = farm.deleted_at
        assert deleted is not None
        if deleted.tzinfo is None:
            deleted = deleted.replace(tzinfo=UTC)
        restore_until = deleted + timedelta(days=MITRA_UNIT_RESTORE_DAYS)
        if datetime.now(UTC) > restore_until:
            raise ConflictError(
                f'Restore window ended ({MITRA_UNIT_RESTORE_DAYS} days after removal)',
                code='mitra_restore_expired',
            )
        shed_rows = await self._repo.count_units_for_farm(farm.id, include_trashed=True)
        if shed_rows > 0:
            raise ConflictError(
                'Remove trashed sheds before restoring this farm profile',
                code='mitra_farm_has_sheds',
            )
        await self._repo.restore_farm_row(farm)
        await self._db.commit()
        await self._db.refresh(farm)
        log.info('mitra_farm_restored', user_id=str(owner_user_id), farm_id=str(farm_id))
        return self._farm_response(farm, [])

    async def purge_farm(self, owner_user_id: uuid.UUID, farm_id: uuid.UUID) -> None:
        farm = await self._repo.get_trashed_farm(owner_user_id, farm_id)
        if farm is None:
            raise NotFoundError('Farm not found', code='mitra_farm_not_found')
        shed_rows = await self._repo.count_units_for_farm(farm.id, include_trashed=True)
        if shed_rows > 0:
            raise ConflictError(
                'Permanently delete every shed before deleting the farm',
                code='mitra_farm_has_sheds',
            )
        await self._repo.hard_delete_farm(farm)
        await self._db.commit()
        log.info('mitra_farm_purged', user_id=str(owner_user_id), farm_id=str(farm_id))

    async def restore_unit(self, owner_user_id: uuid.UUID, unit_id: uuid.UUID) -> FarmUnitResponse:
        unit = await self._repo.get_trashed_unit(owner_user_id, unit_id)
        if unit is None:
            raise NotFoundError('Farm or shed not found', code='mitra_unit_not_found')
        deleted = unit.deleted_at
        assert deleted is not None
        if deleted.tzinfo is None:
            deleted = deleted.replace(tzinfo=UTC)
        restore_until = deleted + timedelta(days=MITRA_UNIT_RESTORE_DAYS)
        if datetime.now(UTC) > restore_until:
            raise ConflictError(
                f'Restore window ended ({MITRA_UNIT_RESTORE_DAYS} days after removal)',
                code='mitra_restore_expired',
            )
        await self._repo.lock_owner_unit_cap(owner_user_id)
        count = await self._repo.count_active_units(owner_user_id)
        if count >= MAX_FARM_UNITS_PER_OWNER:
            raise ConflictError(
                f'You can register at most {MAX_FARM_UNITS_PER_OWNER} farms or sheds',
                code='mitra_unit_cap',
            )
        farm_row = await self._repo.get_farm_row(owner_user_id, unit.farm_id)
        if farm_row is not None and farm_row.deleted_at is not None:
            farm_row.deleted_at = None
        await self._repo.restore_unit_row(unit)
        await self._db.commit()
        await self._db.refresh(unit)
        log.info('mitra_unit_restored', user_id=str(owner_user_id), unit_id=str(unit_id))
        return FarmUnitResponse.model_validate(unit)

    async def _assert_unit_purge_allowed(self, unit_id: uuid.UUID) -> None:
        sale_count = await self._repo.count_billing_sales_for_unit(unit_id)
        if sale_count > 0:
            open_invoices = await self._repo.list_distinct_invoices_for_unit(unit_id, limit=10)
            open_with_balance = [
                {'invoice_no': inv, 'balance_inr': str(bal)}
                for inv, bal in open_invoices
                if bal > 0
            ]
            raise ConflictError(
                'This shed has Bill Book invoices on file. They are kept for audit. '
                'Restore the shed to void or collect payment, or leave it in Trash. '
                'Permanent delete is only allowed when no bills were ever issued on this shed.',
                code='mitra_unit_billing_blocks_purge',
                details={
                    'billing_sale_rows': sale_count,
                    'open_invoices': open_with_balance,
                },
            )
        if await self._repo.unit_has_prior_rollup_as_target(unit_id):
            raise ConflictError(
                'This shed has a collecting invoice that rolled prior balances. '
                'Restore the shed and cancel that invoice first.',
                code='mitra_unit_billing_blocks_purge',
                details={'reason': 'prior_rollup_target'},
            )

    async def purge_unit(self, owner_user_id: uuid.UUID, unit_id: uuid.UUID) -> None:
        unit = await self._repo.get_trashed_unit(owner_user_id, unit_id)
        if unit is None:
            raise NotFoundError('Farm or shed not found', code='mitra_unit_not_found')
        await self._assert_unit_purge_allowed(unit.id)
        await drop_export_cache(owner_user_id, unit.id)
        await self._repo.hard_delete_unit(unit)
        await self._db.commit()
        log.info('mitra_unit_purged', user_id=str(owner_user_id), unit_id=str(unit_id))

    async def list_daily_records(
        self,
        owner_user_id: uuid.UUID,
        unit_id: uuid.UUID,
        *,
        from_date: date | None,
        to_date: date | None,
        limit: int,
        offset: int,
    ) -> DailyRecordListResponse:
        unit = await self._require_unit_or_trashed(owner_user_id, unit_id)
        self._require_daily_type(unit)
        self._validate_date_range(from_date, to_date)
        rows, total = await self._repo.list_daily_records(
            unit.id, from_date=from_date, to_date=to_date, limit=limit, offset=offset
        )
        return DailyRecordListResponse(
            items=[self._daily_response(r) for r in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def upsert_daily_record(
        self, owner_user_id: uuid.UUID, unit_id: uuid.UUID, payload: DailyRecordUpsertRequest
    ) -> DailyRecordResponse:
        unit = await self._require_unit(owner_user_id, unit_id)
        farm_type = FarmUnitType(unit.farm_type)
        self._require_daily_type(unit)
        try:
            clean = validate_daily_data(farm_type, payload.data)
        except ValidationError as exc:
            raise _record_validation_error(exc) from None
        except ValueError as exc:
            raise AppError(str(exc), code='mitra_wrong_record_kind') from None
        assert_daily_record_date_allowed(unit, payload.record_date)
        existing = await self._repo.get_daily_by_date(unit.id, payload.record_date)
        if existing is None:
            row = MitraDailyRecord(unit_id=unit.id, record_date=payload.record_date, data=clean)
            await self._repo.add_daily(row)
        else:
            existing.data = clean
            row = existing
        await self.sync_unit_inventory(unit)
        await self._db.commit()
        await self._db.refresh(row)
        await drop_export_cache(owner_user_id, unit.id)
        log.info(
            'mitra_daily_upserted',
            user_id=str(owner_user_id),
            unit_id=str(unit_id),
            record_date=str(payload.record_date),
        )
        return self._daily_response(row)

    async def update_daily_record(
        self,
        owner_user_id: uuid.UUID,
        unit_id: uuid.UUID,
        record_id: uuid.UUID,
        payload: DailyRecordUpsertRequest,
    ) -> DailyRecordResponse:
        unit = await self._require_unit(owner_user_id, unit_id)
        farm_type = FarmUnitType(unit.farm_type)
        self._require_daily_type(unit)
        row = await self._repo.get_daily_record(unit.id, record_id)
        if row is None:
            raise NotFoundError('Record not found', code='mitra_record_not_found')
        try:
            clean = validate_daily_data(farm_type, payload.data)
        except ValidationError as exc:
            raise _record_validation_error(exc) from None
        except ValueError as exc:
            raise AppError(str(exc), code='mitra_wrong_record_kind') from None
        assert_daily_record_date_allowed(unit, payload.record_date)
        if payload.record_date != row.record_date:
            clash = await self._repo.get_daily_by_date(unit.id, payload.record_date)
            if clash is not None and clash.id != row.id:
                raise ConflictError(
                    'A record for this date already exists on this unit',
                    code='mitra_record_date_conflict',
                )
        row.record_date = payload.record_date
        row.data = clean
        await self.sync_unit_inventory(unit)
        await self._db.commit()
        await self._db.refresh(row)
        await drop_export_cache(owner_user_id, unit.id)
        log.info(
            'mitra_daily_updated',
            user_id=str(owner_user_id),
            unit_id=str(unit_id),
            record_id=str(record_id),
        )
        return self._daily_response(row)

    async def delete_daily_record(
        self, owner_user_id: uuid.UUID, unit_id: uuid.UUID, record_id: uuid.UUID
    ) -> None:
        unit = await self._require_unit(owner_user_id, unit_id)
        self._require_daily_type(unit)
        row = await self._repo.get_daily_record(unit.id, record_id)
        if row is None:
            raise NotFoundError('Record not found', code='mitra_record_not_found')
        await self._repo.delete_daily(row)
        await self.sync_unit_inventory(unit)
        await self._db.commit()
        await drop_export_cache(owner_user_id, unit.id)
        log.info(
            'mitra_daily_deleted',
            user_id=str(owner_user_id),
            unit_id=str(unit_id),
            record_id=str(record_id),
        )

    async def list_hatchery_batches(
        self,
        owner_user_id: uuid.UUID,
        unit_id: uuid.UUID,
        *,
        limit: int,
        offset: int,
    ) -> HatcheryBatchListResponse:
        unit = await self._require_unit(owner_user_id, unit_id)
        self._require_hatchery_type(unit)
        rows, total = await self._repo.list_hatchery_batches(unit.id, limit=limit, offset=offset)
        return HatcheryBatchListResponse(
            items=[self._batch_response(r) for r in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def create_hatchery_batch(
        self, owner_user_id: uuid.UUID, unit_id: uuid.UUID, payload: HatcheryBatchUpsertRequest
    ) -> HatcheryBatchResponse:
        unit = await self._require_unit(owner_user_id, unit_id)
        self._require_hatchery_type(unit)
        try:
            clean = validate_hatchery_batch(payload.data)
        except ValidationError as exc:
            raise _record_validation_error(exc, hatchery=True) from None
        batch_code = (payload.batch_code or clean.get('batch_code') or '').strip()
        if not batch_code:
            raise AppError('batch_code is required', code='mitra_batch_code_required')
        clean['batch_code'] = batch_code
        if await self._repo.get_hatchery_by_code(unit.id, batch_code):
            raise ConflictError(
                'Batch code already exists for this hatchery unit',
                code='mitra_batch_duplicate',
            )
        row = MitraHatcheryBatch(unit_id=unit.id, batch_code=batch_code, data=clean)
        await self._repo.add_hatchery_batch(row)
        await self._db.commit()
        await self._db.refresh(row)
        log.info(
            'mitra_hatchery_batch_created',
            user_id=str(owner_user_id),
            unit_id=str(unit_id),
            batch_code=batch_code,
        )
        return self._batch_response(row)

    async def update_hatchery_batch(
        self,
        owner_user_id: uuid.UUID,
        unit_id: uuid.UUID,
        batch_id: uuid.UUID,
        payload: HatcheryBatchUpsertRequest,
    ) -> HatcheryBatchResponse:
        unit = await self._require_unit(owner_user_id, unit_id)
        self._require_hatchery_type(unit)
        row = await self._repo.get_hatchery_batch(unit.id, batch_id)
        if row is None:
            raise NotFoundError('Batch not found', code='mitra_batch_not_found')
        try:
            clean = validate_hatchery_batch(payload.data)
        except ValidationError as exc:
            raise _record_validation_error(exc, hatchery=True) from None
        batch_code = (payload.batch_code or clean.get('batch_code') or row.batch_code).strip()
        clean['batch_code'] = batch_code
        if batch_code != row.batch_code and await self._repo.get_hatchery_by_code(unit.id, batch_code):
            raise ConflictError(
                'Batch code already exists for this hatchery unit',
                code='mitra_batch_duplicate',
            )
        row.batch_code = batch_code
        row.data = clean
        await self._db.commit()
        await self._db.refresh(row)
        return self._batch_response(row)

    async def delete_hatchery_batch(
        self, owner_user_id: uuid.UUID, unit_id: uuid.UUID, batch_id: uuid.UUID
    ) -> None:
        unit = await self._require_unit(owner_user_id, unit_id)
        self._require_hatchery_type(unit)
        row = await self._repo.get_hatchery_batch(unit.id, batch_id)
        if row is None:
            raise NotFoundError('Batch not found', code='mitra_batch_not_found')
        await self._repo.delete_hatchery_batch(row)
        await self._db.commit()

    async def _require_farm(self, owner_user_id: uuid.UUID, farm_id: uuid.UUID) -> MitraFarm:
        farm = await self._repo.get_farm_for_owner(owner_user_id, farm_id)
        if farm is None:
            raise NotFoundError('Farm not found', code='mitra_farm_not_found')
        return farm

    async def _require_unit(self, owner_user_id: uuid.UUID, unit_id: uuid.UUID) -> MitraFarmUnit:
        unit = await self._repo.get_unit_for_owner(owner_user_id, unit_id)
        if unit is None:
            raise NotFoundError('Farm or shed not found', code='mitra_unit_not_found')
        return unit

    async def _require_unit_or_trashed(
        self, owner_user_id: uuid.UUID, unit_id: uuid.UUID
    ) -> MitraFarmUnit:
        """Active or soft-deleted shed — for read-only export before purge."""
        unit = await self._repo.get_unit_for_owner(owner_user_id, unit_id)
        if unit is None:
            unit = await self._repo.get_trashed_unit(owner_user_id, unit_id)
        if unit is None:
            raise NotFoundError('Farm or shed not found', code='mitra_unit_not_found')
        return unit

    @staticmethod
    def _require_daily_type(unit: MitraFarmUnit) -> None:
        if FarmUnitType(unit.farm_type) not in DAILY_RECORD_TYPES:
            raise AppError(
                'This unit type uses hatchery batches, not daily flock rows',
                code='mitra_wrong_record_kind',
            )

    @staticmethod
    def _require_hatchery_type(unit: MitraFarmUnit) -> None:
        if FarmUnitType(unit.farm_type) is not FarmUnitType.HATCHERY:
            raise AppError(
                'Daily flock records are used for this unit type; hatchery batches are not',
                code='mitra_wrong_record_kind',
            )

    @staticmethod
    def _validate_date_range(from_date: date | None, to_date: date | None) -> None:
        if from_date is not None and to_date is not None and from_date > to_date:
            raise AppError('from_date must not be after to_date', code='mitra_invalid_date_range')

    @staticmethod
    def _daily_response(row: MitraDailyRecord) -> DailyRecordResponse:
        return DailyRecordResponse(
            id=row.id,
            unit_id=row.unit_id,
            record_date=row.record_date,
            data=row.data,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    @staticmethod
    def _batch_response(row: MitraHatcheryBatch) -> HatcheryBatchResponse:
        return HatcheryBatchResponse(
            id=row.id,
            unit_id=row.unit_id,
            batch_code=row.batch_code,
            data=row.data,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
