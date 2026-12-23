from __future__ import annotations

import contextlib
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.mitra import (
    MitraBillingCustomer,
    MitraBillingPriorRollup,
    MitraBillingSale,
    MitraDailyRecord,
    MitraExpense,
    MitraFarm,
    MitraFarmUnit,
    MitraFeedFormula,
    MitraGstRateSlab,
    MitraHatcheryBatch,
    MitraUnitBillingSettings,
    MitraUnitInventory,
)
from app.db.models.profile import UserProfile
from app.db.models.users import User
from app.modules.mitra.record_book import compute_live_birds

_MITRA_UNIT_CAP_LOCK_NS = 'mitra_unit_cap'


class MitraRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def lock_owner_unit_cap(self, owner_user_id: uuid.UUID) -> None:
        """Serialize create-unit for this owner (cap has no DB unique). Released on commit/rollback."""
        await self.db.execute(
            text('SELECT pg_advisory_xact_lock(hashtext(:ns), hashtext(:owner))'),
            {'ns': _MITRA_UNIT_CAP_LOCK_NS, 'owner': str(owner_user_id)},
        )

    async def count_active_units(self, owner_user_id: uuid.UUID) -> int:
        stmt = (
            select(func.count())
            .select_from(MitraFarmUnit)
            .where(MitraFarmUnit.owner_user_id == owner_user_id, MitraFarmUnit.deleted_at.is_(None))
        )
        return int((await self.db.execute(stmt)).scalar_one())

    async def list_farms(self, owner_user_id: uuid.UUID) -> list[MitraFarm]:
        stmt = (
            select(MitraFarm)
            .where(MitraFarm.owner_user_id == owner_user_id, MitraFarm.deleted_at.is_(None))
            .order_by(MitraFarm.created_at.asc())
        )
        return list((await self.db.execute(stmt)).scalars().all())

    async def get_farm_for_owner(self, owner_user_id: uuid.UUID, farm_id: uuid.UUID) -> MitraFarm | None:
        stmt = select(MitraFarm).where(
            MitraFarm.id == farm_id,
            MitraFarm.owner_user_id == owner_user_id,
            MitraFarm.deleted_at.is_(None),
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def get_farm_row(self, owner_user_id: uuid.UUID, farm_id: uuid.UUID) -> MitraFarm | None:
        """Farm row including soft-deleted."""
        stmt = select(MitraFarm).where(
            MitraFarm.id == farm_id,
            MitraFarm.owner_user_id == owner_user_id,
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def add_farm(self, farm: MitraFarm) -> MitraFarm:
        self.db.add(farm)
        await self.db.flush()
        return farm

    async def soft_delete_farm(self, farm: MitraFarm) -> None:
        from datetime import UTC, datetime

        now = datetime.now(UTC)
        farm.deleted_at = now

    async def list_units_for_farm(self, farm_id: uuid.UUID) -> list[MitraFarmUnit]:
        stmt = (
            select(MitraFarmUnit)
            .where(MitraFarmUnit.farm_id == farm_id, MitraFarmUnit.deleted_at.is_(None))
            .order_by(MitraFarmUnit.created_at.asc())
        )
        return list((await self.db.execute(stmt)).scalars().all())

    async def count_units_for_farm(self, farm_id: uuid.UUID, *, include_trashed: bool = False) -> int:
        filters = [MitraFarmUnit.farm_id == farm_id]
        if not include_trashed:
            filters.append(MitraFarmUnit.deleted_at.is_(None))
        stmt = select(func.count()).select_from(MitraFarmUnit).where(*filters)
        return int((await self.db.execute(stmt)).scalar_one())

    async def list_trashed_farms(
        self, owner_user_id: uuid.UUID, *, not_older_than
    ) -> list[MitraFarm]:
        stmt = (
            select(MitraFarm)
            .where(
                MitraFarm.owner_user_id == owner_user_id,
                MitraFarm.deleted_at.is_not(None),
                MitraFarm.deleted_at >= not_older_than,
            )
            .order_by(MitraFarm.deleted_at.desc())
        )
        return list((await self.db.execute(stmt)).scalars().all())

    async def get_trashed_farm(self, owner_user_id: uuid.UUID, farm_id: uuid.UUID) -> MitraFarm | None:
        stmt = select(MitraFarm).where(
            MitraFarm.id == farm_id,
            MitraFarm.owner_user_id == owner_user_id,
            MitraFarm.deleted_at.is_not(None),
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def restore_farm_row(self, farm: MitraFarm) -> None:
        farm.deleted_at = None

    async def hard_delete_farm(self, farm: MitraFarm) -> None:
        await self.db.delete(farm)

    async def next_shed_number(self, farm_id: uuid.UUID) -> int:
        """Next Shed N index based on max existing Shed N among active+trashed units."""
        stmt = select(MitraFarmUnit.name).where(MitraFarmUnit.farm_id == farm_id)
        names = list((await self.db.execute(stmt)).scalars().all())
        max_n = 0
        for name in names:
            if isinstance(name, str) and name.startswith('Shed '):
                tail = name[5:].strip()
                if tail.isdigit():
                    max_n = max(max_n, int(tail))
        return max_n + 1

    async def list_units(self, owner_user_id: uuid.UUID) -> list[MitraFarmUnit]:
        stmt = (
            select(MitraFarmUnit)
            .where(MitraFarmUnit.owner_user_id == owner_user_id, MitraFarmUnit.deleted_at.is_(None))
            .order_by(MitraFarmUnit.created_at.asc())
        )
        return list((await self.db.execute(stmt)).scalars().all())

    async def get_unit_for_owner(self, owner_user_id: uuid.UUID, unit_id: uuid.UUID) -> MitraFarmUnit | None:
        stmt = select(MitraFarmUnit).where(
            MitraFarmUnit.id == unit_id,
            MitraFarmUnit.owner_user_id == owner_user_id,
            MitraFarmUnit.deleted_at.is_(None),
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def add_unit(self, unit: MitraFarmUnit) -> MitraFarmUnit:
        self.db.add(unit)
        await self.db.flush()
        return unit

    async def soft_delete_unit(self, unit: MitraFarmUnit) -> None:
        from datetime import UTC, datetime

        unit.deleted_at = datetime.now(UTC)

    async def list_trashed_units(
        self, owner_user_id: uuid.UUID, *, not_older_than
    ) -> list[MitraFarmUnit]:
        stmt = (
            select(MitraFarmUnit)
            .where(
                MitraFarmUnit.owner_user_id == owner_user_id,
                MitraFarmUnit.deleted_at.is_not(None),
                MitraFarmUnit.deleted_at >= not_older_than,
            )
            .order_by(MitraFarmUnit.deleted_at.desc())
        )
        return list((await self.db.execute(stmt)).scalars().all())

    async def get_trashed_unit(self, owner_user_id: uuid.UUID, unit_id: uuid.UUID) -> MitraFarmUnit | None:
        stmt = select(MitraFarmUnit).where(
            MitraFarmUnit.id == unit_id,
            MitraFarmUnit.owner_user_id == owner_user_id,
            MitraFarmUnit.deleted_at.is_not(None),
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def restore_unit_row(self, unit: MitraFarmUnit) -> None:
        unit.deleted_at = None

    async def hard_delete_unit(self, unit: MitraFarmUnit) -> None:
        await self.db.delete(unit)

    async def list_daily_records(
        self,
        unit_id: uuid.UUID,
        *,
        from_date: date | None = None,
        to_date: date | None = None,
        limit: int = 366,
        offset: int = 0,
    ) -> tuple[list[MitraDailyRecord], int]:
        filters = [MitraDailyRecord.unit_id == unit_id]
        if from_date is not None:
            filters.append(MitraDailyRecord.record_date >= from_date)
        if to_date is not None:
            filters.append(MitraDailyRecord.record_date <= to_date)
        count_stmt = select(func.count()).select_from(MitraDailyRecord).where(*filters)
        total = int((await self.db.execute(count_stmt)).scalar_one())
        stmt = (
            select(MitraDailyRecord)
            .where(*filters)
            .order_by(MitraDailyRecord.record_date.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = list((await self.db.execute(stmt)).scalars().all())
        return rows, total

    async def list_all_daily_records_for_unit(self, unit_id: uuid.UUID) -> list[MitraDailyRecord]:
        stmt = (
            select(MitraDailyRecord)
            .where(MitraDailyRecord.unit_id == unit_id)
            .order_by(MitraDailyRecord.record_date.asc())
            .limit(800)
        )
        return list((await self.db.execute(stmt)).scalars().all())

    async def list_daily_records_for_units(
        self, unit_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, list[MitraDailyRecord]]:
        if not unit_ids:
            return {}
        stmt = (
            select(MitraDailyRecord)
            .where(MitraDailyRecord.unit_id.in_(unit_ids))
            .order_by(MitraDailyRecord.unit_id, MitraDailyRecord.record_date.asc())
        )
        rows = list((await self.db.execute(stmt)).scalars().all())
        out: dict[uuid.UUID, list[MitraDailyRecord]] = {uid: [] for uid in unit_ids}
        for row in rows:
            out.setdefault(row.unit_id, []).append(row)
        return out

    async def get_daily_record(self, unit_id: uuid.UUID, record_id: uuid.UUID) -> MitraDailyRecord | None:
        stmt = select(MitraDailyRecord).where(
            MitraDailyRecord.id == record_id, MitraDailyRecord.unit_id == unit_id
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def get_daily_by_date(self, unit_id: uuid.UUID, record_date: date) -> MitraDailyRecord | None:
        stmt = select(MitraDailyRecord).where(
            MitraDailyRecord.unit_id == unit_id, MitraDailyRecord.record_date == record_date
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def add_daily(self, row: MitraDailyRecord) -> MitraDailyRecord:
        self.db.add(row)
        await self.db.flush()
        return row

    async def delete_daily(self, row: MitraDailyRecord) -> None:
        await self.db.delete(row)

    async def list_hatchery_batches(
        self,
        unit_id: uuid.UUID,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[MitraHatcheryBatch], int]:
        filters = [MitraHatcheryBatch.unit_id == unit_id]
        count_stmt = select(func.count()).select_from(MitraHatcheryBatch).where(*filters)
        total = int((await self.db.execute(count_stmt)).scalar_one())
        stmt = (
            select(MitraHatcheryBatch)
            .where(*filters)
            .order_by(MitraHatcheryBatch.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = list((await self.db.execute(stmt)).scalars().all())
        return rows, total

    async def get_hatchery_batch(self, unit_id: uuid.UUID, batch_id: uuid.UUID) -> MitraHatcheryBatch | None:
        stmt = select(MitraHatcheryBatch).where(
            MitraHatcheryBatch.id == batch_id, MitraHatcheryBatch.unit_id == unit_id
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def get_hatchery_by_code(self, unit_id: uuid.UUID, batch_code: str) -> MitraHatcheryBatch | None:
        stmt = select(MitraHatcheryBatch).where(
            MitraHatcheryBatch.unit_id == unit_id, MitraHatcheryBatch.batch_code == batch_code
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def add_hatchery_batch(self, row: MitraHatcheryBatch) -> MitraHatcheryBatch:
        self.db.add(row)
        await self.db.flush()
        return row

    async def delete_hatchery_batch(self, row: MitraHatcheryBatch) -> None:
        await self.db.delete(row)

    async def list_billing_sales(
        self,
        unit_id: uuid.UUID,
        *,
        from_date: date | None = None,
        to_date: date | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[MitraBillingSale], int]:
        filters = [MitraBillingSale.unit_id == unit_id]
        if from_date is not None:
            filters.append(MitraBillingSale.sale_date >= from_date)
        if to_date is not None:
            filters.append(MitraBillingSale.sale_date <= to_date)
        count_stmt = select(func.count()).select_from(MitraBillingSale).where(*filters)
        total = int((await self.db.execute(count_stmt)).scalar_one())
        stmt = (
            select(MitraBillingSale)
            .where(*filters)
            .order_by(MitraBillingSale.sale_date.desc(), MitraBillingSale.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list((await self.db.execute(stmt)).scalars().all()), total

    async def list_billing_sales_by_invoice(
        self, unit_id: uuid.UUID, invoice_no: str
    ) -> list[MitraBillingSale]:
        stmt = (
            select(MitraBillingSale)
            .where(MitraBillingSale.unit_id == unit_id, MitraBillingSale.invoice_no == invoice_no)
            .order_by(MitraBillingSale.created_at.asc())
        )
        return list((await self.db.execute(stmt)).scalars().all())

    async def get_billing_sale(self, unit_id: uuid.UUID, sale_id: uuid.UUID) -> MitraBillingSale | None:
        stmt = select(MitraBillingSale).where(
            MitraBillingSale.id == sale_id, MitraBillingSale.unit_id == unit_id
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def get_billing_by_invoice(self, unit_id: uuid.UUID, invoice_no: str) -> MitraBillingSale | None:
        stmt = select(MitraBillingSale).where(
            MitraBillingSale.unit_id == unit_id, MitraBillingSale.invoice_no == invoice_no
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def add_billing_sale(self, row: MitraBillingSale) -> MitraBillingSale:
        self.db.add(row)
        await self.db.flush()
        return row

    async def list_all_billing_sales_for_unit(self, unit_id: uuid.UUID) -> list[MitraBillingSale]:
        stmt = (
            select(MitraBillingSale)
            .where(MitraBillingSale.unit_id == unit_id)
            .order_by(MitraBillingSale.sale_date.asc(), MitraBillingSale.created_at.asc())
        )
        return list((await self.db.execute(stmt)).scalars().all())

    async def get_unit_inventory(self, unit_id: uuid.UUID) -> MitraUnitInventory | None:
        stmt = select(MitraUnitInventory).where(MitraUnitInventory.unit_id == unit_id)
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def upsert_unit_inventory(self, row: MitraUnitInventory) -> MitraUnitInventory:
        from datetime import UTC, datetime

        row.updated_at = datetime.now(UTC)
        existing = await self.get_unit_inventory(row.unit_id)
        if existing is None:
            self.db.add(row)
            await self.db.flush()
            return row
        existing.culls_stock = row.culls_stock
        existing.eggs_available = row.eggs_available
        existing.eggs_lifetime = row.eggs_lifetime
        existing.breakage_cumulative = row.breakage_cumulative
        existing.updated_at = row.updated_at
        await self.db.flush()
        return existing

    async def list_billing_customers(
        self, owner_user_id: uuid.UUID, *, q: str | None = None, limit: int = 20
    ) -> list[MitraBillingCustomer]:
        filters = [MitraBillingCustomer.owner_user_id == owner_user_id]
        if q:
            qstrip = q.strip()
            ors = [
                MitraBillingCustomer.name.ilike(f'%{qstrip}%'),
                MitraBillingCustomer.customer_code.ilike(f'%{qstrip}%'),
            ]
            with contextlib.suppress(ValueError):
                ors.append(MitraBillingCustomer.id == uuid.UUID(qstrip))
            filters.append(or_(*ors))
        stmt = (
            select(MitraBillingCustomer)
            .where(*filters)
            .order_by(MitraBillingCustomer.name.asc())
            .limit(limit)
        )
        return list((await self.db.execute(stmt)).scalars().all())

    async def next_customer_code(self, owner_user_id: uuid.UUID) -> str:
        stmt = (
            select(func.count())
            .select_from(MitraBillingCustomer)
            .where(MitraBillingCustomer.owner_user_id == owner_user_id)
        )
        count = int((await self.db.execute(stmt)).scalar_one())
        return f'CUST-{(count + 1):05d}'

    async def get_billing_customer_by_code(
        self, owner_user_id: uuid.UUID, customer_code: str
    ) -> MitraBillingCustomer | None:
        code = customer_code.strip().upper()
        stmt = select(MitraBillingCustomer).where(
            MitraBillingCustomer.owner_user_id == owner_user_id,
            func.upper(MitraBillingCustomer.customer_code) == code,
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def get_billing_customer(
        self, owner_user_id: uuid.UUID, customer_id: uuid.UUID
    ) -> MitraBillingCustomer | None:
        stmt = select(MitraBillingCustomer).where(
            MitraBillingCustomer.id == customer_id,
            MitraBillingCustomer.owner_user_id == owner_user_id,
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def add_billing_customer(self, row: MitraBillingCustomer) -> MitraBillingCustomer:
        if not row.customer_code:
            row.customer_code = await self.next_customer_code(row.owner_user_id)
        self.db.add(row)
        await self.db.flush()
        return row

    async def list_farm_customer_open_invoice_balances(
        self,
        owner_user_id: uuid.UUID,
        farm_id: uuid.UUID,
        customer_id: uuid.UUID,
        *,
        exclude_invoice_no: str | None = None,
        exclude_unit_id: uuid.UUID | None = None,
    ) -> list[tuple[str, uuid.UUID, date, Decimal]]:
        """Invoice-level open balances for a customer on one farm (not already rolled)."""
        stmt = (
            select(
                MitraBillingSale.invoice_no,
                MitraBillingSale.unit_id,
                func.min(MitraBillingSale.sale_date).label('sale_date'),
                func.sum(MitraBillingSale.balance_inr).label('balance_inr'),
            )
            .join(MitraFarmUnit, MitraFarmUnit.id == MitraBillingSale.unit_id)
            .join(MitraFarm, MitraFarm.id == MitraFarmUnit.farm_id)
            .where(
                MitraFarm.owner_user_id == owner_user_id,
                MitraFarmUnit.farm_id == farm_id,
                MitraBillingSale.billing_customer_id == customer_id,
                MitraBillingSale.voided_at.is_(None),
                MitraBillingSale.balance_inr > 0,
            )
            .group_by(MitraBillingSale.invoice_no, MitraBillingSale.unit_id)
            .order_by(func.min(MitraBillingSale.sale_date), MitraBillingSale.invoice_no)
        )
        if exclude_invoice_no and exclude_unit_id:
            stmt = stmt.where(
                ~(
                    (MitraBillingSale.invoice_no == exclude_invoice_no)
                    & (MitraBillingSale.unit_id == exclude_unit_id)
                )
            )
        rows = (await self.db.execute(stmt)).all()
        out: list[tuple[str, uuid.UUID, date, Decimal]] = []
        for inv, uid, sale_date, bal in rows:
            rolled = await self.get_prior_rollup_source(uid, inv)
            if rolled is not None:
                continue
            out.append((str(inv), uid, sale_date, Decimal(str(bal)).quantize(Decimal('0.01'))))
        return out

    async def get_prior_rollup_source(
        self, source_unit_id: uuid.UUID, source_invoice_no: str
    ) -> MitraBillingPriorRollup | None:
        stmt = select(MitraBillingPriorRollup).where(
            MitraBillingPriorRollup.source_unit_id == source_unit_id,
            MitraBillingPriorRollup.source_invoice_no == source_invoice_no,
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def list_prior_rollups_for_target(
        self, target_unit_id: uuid.UUID, target_invoice_no: str
    ) -> list[MitraBillingPriorRollup]:
        stmt = select(MitraBillingPriorRollup).where(
            MitraBillingPriorRollup.target_unit_id == target_unit_id,
            MitraBillingPriorRollup.target_invoice_no == target_invoice_no,
        )
        return list((await self.db.execute(stmt)).scalars().all())

    async def add_prior_rollup(self, row: MitraBillingPriorRollup) -> MitraBillingPriorRollup:
        self.db.add(row)
        await self.db.flush()
        return row

    async def delete_prior_rollup(self, row: MitraBillingPriorRollup) -> None:
        await self.db.delete(row)

    async def delete_billing_sale(self, row: MitraBillingSale) -> None:
        await self.db.delete(row)

    async def count_billing_sales_for_unit(self, unit_id: uuid.UUID) -> int:
        stmt = (
            select(func.count())
            .select_from(MitraBillingSale)
            .where(MitraBillingSale.unit_id == unit_id)
        )
        return int((await self.db.execute(stmt)).scalar_one())

    async def list_distinct_invoices_for_unit(
        self, unit_id: uuid.UUID, *, limit: int = 20
    ) -> list[tuple[str, Decimal]]:
        stmt = (
            select(
                MitraBillingSale.invoice_no,
                func.sum(MitraBillingSale.balance_inr).label('balance_inr'),
            )
            .where(MitraBillingSale.unit_id == unit_id, MitraBillingSale.voided_at.is_(None))
            .group_by(MitraBillingSale.invoice_no)
            .order_by(func.min(MitraBillingSale.sale_date).desc())
            .limit(limit)
        )
        rows = (await self.db.execute(stmt)).all()
        return [(str(inv), Decimal(str(bal)).quantize(Decimal('0.01'))) for inv, bal in rows]

    async def unit_has_prior_rollup_as_target(self, unit_id: uuid.UUID) -> bool:
        stmt = (
            select(func.count())
            .select_from(MitraBillingPriorRollup)
            .where(MitraBillingPriorRollup.target_unit_id == unit_id)
        )
        return int((await self.db.execute(stmt)).scalar_one()) > 0

    async def list_expenses(
        self,
        unit_id: uuid.UUID,
        *,
        from_date: date | None = None,
        to_date: date | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[MitraExpense], int]:
        filters = [MitraExpense.unit_id == unit_id]
        if from_date is not None:
            filters.append(MitraExpense.expense_date >= from_date)
        if to_date is not None:
            filters.append(MitraExpense.expense_date <= to_date)
        count_stmt = select(func.count()).select_from(MitraExpense).where(*filters)
        total = int((await self.db.execute(count_stmt)).scalar_one())
        stmt = (
            select(MitraExpense)
            .where(*filters)
            .order_by(MitraExpense.expense_date.desc(), MitraExpense.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list((await self.db.execute(stmt)).scalars().all()), total

    async def get_expense(self, unit_id: uuid.UUID, expense_id: uuid.UUID) -> MitraExpense | None:
        stmt = select(MitraExpense).where(MitraExpense.id == expense_id, MitraExpense.unit_id == unit_id)
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def get_expense_by_bill(self, unit_id: uuid.UUID, bill_no: str) -> MitraExpense | None:
        stmt = select(MitraExpense).where(MitraExpense.unit_id == unit_id, MitraExpense.bill_no == bill_no)
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def add_expense(self, row: MitraExpense) -> MitraExpense:
        self.db.add(row)
        await self.db.flush()
        return row

    async def delete_expense(self, row: MitraExpense) -> None:
        await self.db.delete(row)

    async def profit_totals(
        self, unit_id: uuid.UUID, *, flock_batch_ref: str | None = None
    ) -> dict[str, Decimal]:
        sale_filters = [MitraBillingSale.unit_id == unit_id]
        exp_filters = [MitraExpense.unit_id == unit_id]
        if flock_batch_ref is not None:
            sale_filters.append(MitraBillingSale.flock_batch_ref == flock_batch_ref)
            exp_filters.append(MitraExpense.flock_batch_ref == flock_batch_ref)

        income = (
            await self.db.execute(
                select(func.coalesce(func.sum(MitraBillingSale.amount_inr), 0)).where(*sale_filters)
            )
        ).scalar_one()
        to_receive = (
            await self.db.execute(
                select(func.coalesce(func.sum(MitraBillingSale.balance_inr), 0)).where(*sale_filters)
            )
        ).scalar_one()
        units_sold_stmt = select(func.coalesce(func.sum(MitraBillingSale.quantity), 0)).where(*sale_filters)
        units_sold = (await self.db.execute(units_sold_stmt)).scalar_one()
        expenses_stmt = select(func.coalesce(func.sum(MitraExpense.amount_inr), 0)).where(*exp_filters)
        expenses = (await self.db.execute(expenses_stmt)).scalar_one()
        to_pay_stmt = select(func.coalesce(func.sum(MitraExpense.balance_inr), 0)).where(*exp_filters)
        to_pay = (await self.db.execute(to_pay_stmt)).scalar_one()

        return {
            'income_inr': Decimal(str(income)),
            'expenses_inr': Decimal(str(expenses)),
            'to_receive_inr': Decimal(str(to_receive)),
            'to_pay_inr': Decimal(str(to_pay)),
            'units_sold': Decimal(str(units_sold)),
        }

    async def list_all_billing_for_export(
        self, unit_id: uuid.UUID, *, limit: int = 5000
    ) -> list[MitraBillingSale]:
        stmt = (
            select(MitraBillingSale)
            .where(MitraBillingSale.unit_id == unit_id)
            .order_by(MitraBillingSale.sale_date.asc())
            .limit(limit)
        )
        return list((await self.db.execute(stmt)).scalars().all())

    async def list_all_expenses_for_export(
        self, unit_id: uuid.UUID, *, limit: int = 5000
    ) -> list[MitraExpense]:
        stmt = (
            select(MitraExpense)
            .where(MitraExpense.unit_id == unit_id)
            .order_by(MitraExpense.expense_date.asc())
            .limit(limit)
        )
        return list((await self.db.execute(stmt)).scalars().all())

    async def get_billing_settings(self, unit_id: uuid.UUID) -> MitraUnitBillingSettings | None:
        stmt = select(MitraUnitBillingSettings).where(MitraUnitBillingSettings.unit_id == unit_id)
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def add_billing_settings(self, row: MitraUnitBillingSettings) -> MitraUnitBillingSettings:
        self.db.add(row)
        await self.db.flush()
        return row

    async def list_gst_slabs(
        self, owner_user_id: uuid.UUID, *, limit: int, offset: int, active_only: bool
    ) -> tuple[list[MitraGstRateSlab], int]:
        filters = [MitraGstRateSlab.owner_user_id == owner_user_id]
        if active_only:
            filters.append(MitraGstRateSlab.is_active.is_(True))
        count_stmt = select(func.count()).select_from(MitraGstRateSlab).where(*filters)
        total = int((await self.db.execute(count_stmt)).scalar_one())
        stmt = (
            select(MitraGstRateSlab)
            .where(*filters)
            .order_by(MitraGstRateSlab.hsn_sac.asc())
            .limit(limit)
            .offset(offset)
        )
        return list((await self.db.execute(stmt)).scalars().all()), total

    async def get_gst_slab(self, owner_user_id: uuid.UUID, slab_id: uuid.UUID) -> MitraGstRateSlab | None:
        stmt = select(MitraGstRateSlab).where(
            MitraGstRateSlab.id == slab_id,
            MitraGstRateSlab.owner_user_id == owner_user_id,
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def get_gst_slab_by_hsn(self, owner_user_id: uuid.UUID, hsn_sac: str) -> MitraGstRateSlab | None:
        key = hsn_sac.strip()
        stmt = select(MitraGstRateSlab).where(
            MitraGstRateSlab.owner_user_id == owner_user_id,
            MitraGstRateSlab.hsn_sac == key,
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def add_gst_slab(self, row: MitraGstRateSlab) -> MitraGstRateSlab:
        self.db.add(row)
        await self.db.flush()
        return row

    async def owner_dashboard_by_unit(
        self,
        owner_user_id: uuid.UUID,
        *,
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> list[dict]:
        """Per-farm cards for the owner dashboard (sheds rolled up under farm)."""
        farms = await self.list_farms(owner_user_id)
        if not farms:
            return []

        units = await self.list_units(owner_user_id)
        units_by_farm: dict[uuid.UUID, list[MitraFarmUnit]] = {}
        for unit in units:
            units_by_farm.setdefault(unit.farm_id, []).append(unit)

        unit_ids = [u.id for u in units]
        sale_map: dict[uuid.UUID, object] = {}
        exp_map: dict[uuid.UUID, object] = {}
        if unit_ids:
            sale_filters = [MitraBillingSale.unit_id.in_(unit_ids)]
            exp_filters = [MitraExpense.unit_id.in_(unit_ids)]
            if from_date is not None:
                sale_filters.append(MitraBillingSale.sale_date >= from_date)
                exp_filters.append(MitraExpense.expense_date >= from_date)
            if to_date is not None:
                sale_filters.append(MitraBillingSale.sale_date <= to_date)
                exp_filters.append(MitraExpense.expense_date <= to_date)

            sale_rows = (
                await self.db.execute(
                    select(
                        MitraBillingSale.unit_id,
                        func.count().label('sale_count'),
                        func.coalesce(func.sum(MitraBillingSale.amount_inr), 0).label('income_inr'),
                        func.coalesce(func.sum(MitraBillingSale.balance_inr), 0).label('to_receive_inr'),
                        func.coalesce(func.sum(MitraBillingSale.quantity), 0).label('units_sold'),
                    )
                    .where(*sale_filters)
                    .group_by(MitraBillingSale.unit_id)
                )
            ).all()
            sale_map = {row.unit_id: row for row in sale_rows}

            exp_rows = (
                await self.db.execute(
                    select(
                        MitraExpense.unit_id,
                        func.count().label('expense_count'),
                        func.coalesce(func.sum(MitraExpense.amount_inr), 0).label('expenses_inr'),
                        func.coalesce(func.sum(MitraExpense.balance_inr), 0).label('to_pay_inr'),
                    )
                    .where(*exp_filters)
                    .group_by(MitraExpense.unit_id)
                )
            ).all()
            exp_map = {row.unit_id: row for row in exp_rows}

        cards: list[dict] = []
        for farm in farms:
            farm_units = units_by_farm.get(farm.id, [])
            income = Decimal('0')
            expenses = Decimal('0')
            to_receive = Decimal('0')
            to_pay = Decimal('0')
            units_sold = Decimal('0')
            sale_count = 0
            expense_count = 0
            for unit in farm_units:
                sale = sale_map.get(unit.id)
                exp = exp_map.get(unit.id)
                if sale:
                    income += Decimal(str(sale.income_inr))
                    to_receive += Decimal(str(sale.to_receive_inr))
                    units_sold += Decimal(str(sale.units_sold))
                    sale_count += int(sale.sale_count)
                if exp:
                    expenses += Decimal(str(exp.expenses_inr))
                    to_pay += Decimal(str(exp.to_pay_inr))
                    expense_count += int(exp.expense_count)
            primary = farm_units[0] if farm_units else None
            cards.append(
                {
                    'farm_id': farm.id,
                    'farm_name': farm.name,
                    'shed_count': len(farm_units),
                    'primary_unit_id': primary.id if primary else None,
                    'unit_id': primary.id if primary else None,
                    'unit_name': farm.name,
                    'farm_type': primary.farm_type if primary else None,
                    'state': farm.state,
                    'district': farm.district,
                    'income_inr': income,
                    'expenses_inr': expenses,
                    'profit_inr': income - expenses,
                    'to_receive_inr': to_receive,
                    'to_pay_inr': to_pay,
                    'units_sold': units_sold,
                    'sale_count': sale_count,
                    'expense_count': expense_count,
                }
            )
        return cards

    async def owner_shed_flock_summaries(self, owner_user_id: uuid.UUID) -> list[dict]:
        """Per-shed flock-book rollups for the owner dashboard sketch."""
        farms = await self.list_farms(owner_user_id)
        if not farms:
            return []
        farm_map = {f.id: f for f in farms}
        units = await self.list_units(owner_user_id)
        cards: list[dict] = []
        today = date.today()
        for unit in units:
            farm = farm_map.get(unit.farm_id)
            if farm is None:
                continue
            rows = (
                await self.db.execute(
                    select(MitraDailyRecord)
                    .where(MitraDailyRecord.unit_id == unit.id)
                    .order_by(MitraDailyRecord.record_date.asc())
                )
            ).scalars().all()
            cum_mort = 0
            eggs_total = 0
            last_age: int | None = None
            for row in rows:
                data = row.data or {}
                mort = data.get('mortality')
                if mort is not None:
                    with contextlib.suppress(TypeError, ValueError):
                        cum_mort += int(mort)
                eggs = data.get('egg_numbers')
                if eggs is not None:
                    with contextlib.suppress(TypeError, ValueError):
                        eggs_total += int(eggs)
                age = data.get('age_days')
                if age is not None:
                    with contextlib.suppress(TypeError, ValueError):
                        last_age = int(age)
            chicks = unit.birds_placed
            flock = compute_live_birds(unit, list(rows))
            age_days = last_age
            if age_days is None and unit.hatch_date is not None:
                age_days = max(0, (today - unit.hatch_date).days + 1)
            place = ', '.join(
                p for p in (farm.village_city, farm.district, farm.state) if p
            ) or None
            cards.append(
                {
                    'farm_id': farm.id,
                    'farm_name': farm.name,
                    'unit_id': unit.id,
                    'shed_name': unit.name,
                    'breed': unit.farm_type,
                    'flock_size': flock,
                    'cumulative_mortality': cum_mort,
                    'current_age_days': age_days,
                    'current_production': eggs_total,
                    'hatch_date': unit.hatch_date,
                    'chicks_received': chicks,
                    'place': place,
                    'record_days': len(rows),
                }
            )
        return cards

    async def owner_recent_sales(
        self,
        owner_user_id: uuid.UUID,
        *,
        from_date: date | None = None,
        to_date: date | None = None,
        limit: int = 20,
    ) -> list[tuple[MitraBillingSale, MitraFarmUnit]]:
        """Latest sale lines across all of the owner's farms."""
        filters = [
            MitraFarmUnit.owner_user_id == owner_user_id,
            MitraFarmUnit.deleted_at.is_(None),
        ]
        if from_date is not None:
            filters.append(MitraBillingSale.sale_date >= from_date)
        if to_date is not None:
            filters.append(MitraBillingSale.sale_date <= to_date)
        stmt = (
            select(MitraBillingSale, MitraFarmUnit)
            .join(MitraFarmUnit, MitraFarmUnit.id == MitraBillingSale.unit_id)
            .where(*filters)
            .order_by(MitraBillingSale.sale_date.desc(), MitraBillingSale.created_at.desc())
            .limit(limit)
        )
        return list((await self.db.execute(stmt)).all())

    async def admin_dashboard_by_unit(
        self,
        *,
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> list[dict]:
        """Per-farm rollups across every non-deleted Mitra unit (admin dashboard)."""
        unit_rows = (
            await self.db.execute(
                select(
                    MitraFarmUnit,
                    User.email,
                    UserProfile.first_name,
                    UserProfile.last_name,
                    MitraFarm.id,
                    MitraFarm.name,
                )
                .join(User, User.id == MitraFarmUnit.owner_user_id)
                .outerjoin(UserProfile, UserProfile.user_id == User.id)
                .join(MitraFarm, MitraFarm.id == MitraFarmUnit.farm_id)
                .where(MitraFarmUnit.deleted_at.is_(None), MitraFarm.deleted_at.is_(None))
                .order_by(MitraFarm.name.asc(), MitraFarmUnit.created_at.asc())
            )
        ).all()
        if not unit_rows:
            return []

        unit_ids = [unit.id for unit, _email, _first, _last, _farm_id, _farm_name in unit_rows]
        sale_filters = [MitraBillingSale.unit_id.in_(unit_ids)]
        exp_filters = [MitraExpense.unit_id.in_(unit_ids)]
        if from_date is not None:
            sale_filters.append(MitraBillingSale.sale_date >= from_date)
            exp_filters.append(MitraExpense.expense_date >= from_date)
        if to_date is not None:
            sale_filters.append(MitraBillingSale.sale_date <= to_date)
            exp_filters.append(MitraExpense.expense_date <= to_date)

        sale_rows = (
            await self.db.execute(
                select(
                    MitraBillingSale.unit_id,
                    func.count().label('sale_count'),
                    func.coalesce(func.sum(MitraBillingSale.amount_inr), 0).label('income_inr'),
                    func.coalesce(func.sum(MitraBillingSale.balance_inr), 0).label('to_receive_inr'),
                    func.coalesce(func.sum(MitraBillingSale.quantity), 0).label('units_sold'),
                )
                .where(*sale_filters)
                .group_by(MitraBillingSale.unit_id)
            )
        ).all()
        sale_map = {row.unit_id: row for row in sale_rows}

        exp_rows = (
            await self.db.execute(
                select(
                    MitraExpense.unit_id,
                    func.count().label('expense_count'),
                    func.coalesce(func.sum(MitraExpense.amount_inr), 0).label('expenses_inr'),
                    func.coalesce(func.sum(MitraExpense.balance_inr), 0).label('to_pay_inr'),
                )
                .where(*exp_filters)
                .group_by(MitraExpense.unit_id)
            )
        ).all()
        exp_map = {row.unit_id: row for row in exp_rows}

        cards: list[dict] = []
        for unit, owner_email, first_name, last_name, farm_id, farm_name in unit_rows:
            sale = sale_map.get(unit.id)
            exp = exp_map.get(unit.id)
            income = Decimal(str(sale.income_inr)) if sale else Decimal('0')
            expenses = Decimal(str(exp.expenses_inr)) if exp else Decimal('0')
            cards.append(
                {
                    'farm_id': farm_id,
                    'farm_name': farm_name,
                    'unit_id': unit.id,
                    'unit_name': unit.name,
                    'farm_type': unit.farm_type,
                    'state': unit.state,
                    'district': unit.district,
                    'owner_user_id': unit.owner_user_id,
                    'owner_email': owner_email,
                    'owner_name': ' '.join(
                        part for part in (first_name or '', last_name or '') if part
                    ).strip(),
                    'income_inr': income,
                    'expenses_inr': expenses,
                    'profit_inr': income - expenses,
                    'to_receive_inr': Decimal(str(sale.to_receive_inr)) if sale else Decimal('0'),
                    'to_pay_inr': Decimal(str(exp.to_pay_inr)) if exp else Decimal('0'),
                    'units_sold': Decimal(str(sale.units_sold)) if sale else Decimal('0'),
                    'sale_count': int(sale.sale_count) if sale else 0,
                    'expense_count': int(exp.expense_count) if exp else 0,
                }
            )
        return cards

    async def admin_sales_by_unit(
        self,
        *,
        from_date: date | None = None,
        to_date: date | None = None,
        sales_limit: int = 50,
    ) -> dict[uuid.UUID, list[MitraBillingSale]]:
        """Latest sales per farm (windowed), capped at ``sales_limit`` lines each."""
        filters = [MitraFarmUnit.deleted_at.is_(None)]
        if from_date is not None:
            filters.append(MitraBillingSale.sale_date >= from_date)
        if to_date is not None:
            filters.append(MitraBillingSale.sale_date <= to_date)

        rn = func.row_number().over(
            partition_by=MitraBillingSale.unit_id,
            order_by=(MitraBillingSale.sale_date.desc(), MitraBillingSale.created_at.desc()),
        ).label('rn')
        ranked = (
            select(MitraBillingSale.id.label('sale_id'), rn)
            .join(MitraFarmUnit, MitraFarmUnit.id == MitraBillingSale.unit_id)
            .where(*filters)
            .subquery()
        )
        stmt = (
            select(MitraBillingSale)
            .join(ranked, MitraBillingSale.id == ranked.c.sale_id)
            .where(ranked.c.rn <= sales_limit)
            .order_by(
                MitraBillingSale.unit_id.asc(),
                MitraBillingSale.sale_date.desc(),
                MitraBillingSale.created_at.desc(),
            )
        )
        rows = list((await self.db.execute(stmt)).scalars().all())
        grouped: dict[uuid.UUID, list[MitraBillingSale]] = {}
        for sale in rows:
            grouped.setdefault(sale.unit_id, []).append(sale)
        return grouped

    # --- feed formulation -------------------------------------------------

    async def list_feed_formulas(self, unit_id: uuid.UUID) -> list[MitraFeedFormula]:
        stmt = (
            select(MitraFeedFormula)
            .where(MitraFeedFormula.unit_id == unit_id)
            .order_by(MitraFeedFormula.effective_from.desc())
        )
        return list((await self.db.execute(stmt)).scalars().all())

    async def get_feed_formula(
        self, owner_user_id: uuid.UUID, unit_id: uuid.UUID, formula_id: uuid.UUID
    ) -> MitraFeedFormula | None:
        stmt = select(MitraFeedFormula).where(
            MitraFeedFormula.id == formula_id,
            MitraFeedFormula.unit_id == unit_id,
            MitraFeedFormula.owner_user_id == owner_user_id,
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def get_feed_formula_on(self, unit_id: uuid.UUID, effective_from: date) -> MitraFeedFormula | None:
        stmt = select(MitraFeedFormula).where(
            MitraFeedFormula.unit_id == unit_id,
            MitraFeedFormula.effective_from == effective_from,
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def add_feed_formula(self, row: MitraFeedFormula) -> MitraFeedFormula:
        self.db.add(row)
        await self.db.flush()
        return row

    async def delete_feed_formula(self, row: MitraFeedFormula) -> None:
        await self.db.delete(row)
        await self.db.flush()

    async def list_daily_records_between(
        self, unit_ids: list[uuid.UUID], from_date: date, to_date: date
    ) -> dict[uuid.UUID, list[MitraDailyRecord]]:
        out: dict[uuid.UUID, list[MitraDailyRecord]] = {uid: [] for uid in unit_ids}
        if not unit_ids:
            return out
        stmt = (
            select(MitraDailyRecord)
            .where(
                MitraDailyRecord.unit_id.in_(unit_ids),
                MitraDailyRecord.record_date >= from_date,
                MitraDailyRecord.record_date <= to_date,
            )
            .order_by(MitraDailyRecord.unit_id, MitraDailyRecord.record_date.asc())
        )
        for row in (await self.db.execute(stmt)).scalars().all():
            out.setdefault(row.unit_id, []).append(row)
        return out
