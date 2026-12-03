from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

import structlog
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.db.models.mitra import MitraDailyRecord, MitraFarm, MitraFarmUnit, MitraHatcheryBatch
from app.modules.mitra.billing_service import MitraBillingMixin
from app.modules.mitra.constants import (
    DAILY_RECORD_TYPES,
    MAX_FARM_UNITS_PER_OWNER,
    MITRA_UNIT_RESTORE_DAYS,
    FarmUnitType,
)
from app.modules.mitra.export_cache import drop_export_cache
from app.modules.mitra.gst_service import MitraGstMixin
from app.modules.mitra.record_schemas import validate_daily_data, validate_hatchery_batch
from app.modules.mitra.repository import MitraRepository
from app.modules.mitra.schemas import (
    DailyRecordListResponse,
    DailyRecordResponse,
    DailyRecordUpsertRequest,
    FarmCreateRequest,
    FarmListResponse,
    FarmResponse,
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
    ShedCreateRequest,
)

log = structlog.get_logger()


def _record_validation_error(exc: ValidationError, *, hatchery: bool = False) -> AppError:
    msg = 'Invalid hatchery batch fields' if hatchery else 'Invalid record fields for this farm type'
    return AppError(msg, code='mitra_record_invalid', details=exc.errors())


class MitraService(MitraBillingMixin, MitraGstMixin):
    def __init__(self, db: AsyncSession) -> None:
        self._db = db
        self._repo = MitraRepository(db)

    def _farm_response(self, farm: MitraFarm, sheds: list[MitraFarmUnit]) -> FarmResponse:
        shed_items = [FarmUnitResponse.model_validate(u) for u in sheds]
        base = FarmResponse.model_validate(farm)
        return base.model_copy(update={'sheds': shed_items, 'shed_count': len(shed_items)})

    async def list_farms(self, owner_user_id: uuid.UUID) -> FarmListResponse:
        farms = await self._repo.list_farms(owner_user_id)
        items: list[FarmResponse] = []
        for farm in farms:
            sheds = await self._repo.list_units_for_farm(farm.id)
            items.append(self._farm_response(farm, sheds))
        return FarmListResponse(items=items, total=len(items), max_units=MAX_FARM_UNITS_PER_OWNER)

    async def get_farm(self, owner_user_id: uuid.UUID, farm_id: uuid.UUID) -> FarmResponse:
        farm = await self._require_farm(owner_user_id, farm_id)
        sheds = await self._repo.list_units_for_farm(farm.id)
        return self._farm_response(farm, sheds)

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
        sheds = await self._repo.list_units_for_farm(farm.id)
        for unit in sheds:
            await self._repo.soft_delete_unit(unit)
            await drop_export_cache(owner_user_id, unit.id)
        await self._repo.soft_delete_farm(farm)
        await self._db.commit()
        log.info('mitra_farm_deleted', user_id=str(owner_user_id), farm_id=str(farm_id), sheds=len(sheds))

    async def add_shed(
        self, owner_user_id: uuid.UUID, farm_id: uuid.UUID, payload: ShedCreateRequest
    ) -> FarmUnitResponse:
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
            hatch_date=payload.hatch_date,
            birds_placed=payload.birds_placed,
            proprietor=payload.proprietor,
        )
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
        await self._repo.lock_owner_unit_cap(owner_user_id)
        count = await self._repo.count_active_units(owner_user_id)
        if count >= MAX_FARM_UNITS_PER_OWNER:
            raise ConflictError(
                f'You can register at most {MAX_FARM_UNITS_PER_OWNER} farms or sheds',
                code='mitra_unit_cap',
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
            hatch_date=payload.hatch_date,
            birds_placed=payload.birds_placed,
            proprietor=payload.proprietor,
        )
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
        await self._db.flush()
        await self._db.commit()
        await self._db.refresh(unit)
        log.info('mitra_unit_updated', user_id=str(owner_user_id), unit_id=str(unit_id), fields=sorted(data))
        return FarmUnitResponse.model_validate(unit)

    async def delete_unit(self, owner_user_id: uuid.UUID, unit_id: uuid.UUID) -> None:
        unit = await self._require_unit(owner_user_id, unit_id)
        await self._repo.soft_delete_unit(unit)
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
            items.append(
                FarmUnitTrashItem(
                    **base.model_dump(),
                    deleted_at=deleted,
                    restore_until=restore_until,
                )
            )
        return FarmUnitTrashListResponse(items=items, restore_days=MITRA_UNIT_RESTORE_DAYS)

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

    async def purge_unit(self, owner_user_id: uuid.UUID, unit_id: uuid.UUID) -> None:
        unit = await self._repo.get_trashed_unit(owner_user_id, unit_id)
        if unit is None:
            raise NotFoundError('Farm or shed not found', code='mitra_unit_not_found')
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
        unit = await self._require_unit(owner_user_id, unit_id)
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
        existing = await self._repo.get_daily_by_date(unit.id, payload.record_date)
        if existing is None:
            row = MitraDailyRecord(unit_id=unit.id, record_date=payload.record_date, data=clean)
            await self._repo.add_daily(row)
        else:
            existing.data = clean
            row = existing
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
        if payload.record_date != row.record_date:
            clash = await self._repo.get_daily_by_date(unit.id, payload.record_date)
            if clash is not None and clash.id != row.id:
                raise ConflictError(
                    'A record for this date already exists on this unit',
                    code='mitra_record_date_conflict',
                )
        row.record_date = payload.record_date
        row.data = clean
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
