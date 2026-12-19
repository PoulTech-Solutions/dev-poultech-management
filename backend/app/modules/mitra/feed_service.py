"""Per-shed feed formulation (raw materials + medicines) and feed cost."""

from __future__ import annotations

import uuid
from datetime import date

import structlog

from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.db.models.mitra import MitraFeedFormula
from app.modules.mitra.feed_formula import compute_formula, formula_for_day, shed_feed_cost
from app.modules.mitra.feed_schemas import (
    FeedCostResponse,
    FeedFormulaCreate,
    FeedFormulaListResponse,
    FeedFormulaResponse,
    FeedFormulaUpdate,
    SheetLineIn,
)

log = structlog.get_logger()

MAX_FEED_COST_SPAN_DAYS = 366
_DATE_TAKEN = 'A feed formula already starts on this date for this shed; edit that one instead'


def _apply_sheet(row: MitraFeedFormula, raw: list[SheetLineIn], medicines: list[SheetLineIn]) -> None:
    totals = compute_formula([x.model_dump() for x in raw], [x.model_dump() for x in medicines])
    row.raw_materials = [line.as_json() for line in totals.raw_lines]
    row.medicines = [line.as_json() for line in totals.medicine_lines]
    row.raw_kg = totals.raw_kg
    row.medicine_kg = totals.medicine_kg
    row.raw_value_inr = totals.raw_value_inr
    row.medicine_value_inr = totals.medicine_value_inr
    row.total_kg = totals.total_kg
    row.total_value_inr = totals.total_value_inr
    row.rate_per_kg_inr = totals.rate_per_kg_inr


class MitraFeedMixin:
    async def list_feed_formulas(
        self, owner_user_id: uuid.UUID, unit_id: uuid.UUID
    ) -> FeedFormulaListResponse:
        unit = await self._require_unit(owner_user_id, unit_id)
        rows = await self._repo.list_feed_formulas(unit.id)
        return FeedFormulaListResponse(
            items=[FeedFormulaResponse.model_validate(r) for r in rows], total=len(rows)
        )

    async def create_feed_formula(
        self, owner_user_id: uuid.UUID, unit_id: uuid.UUID, payload: FeedFormulaCreate
    ) -> FeedFormulaResponse:
        unit = await self._require_unit(owner_user_id, unit_id)
        if await self._repo.get_feed_formula_on(unit.id, payload.effective_from):
            raise ConflictError(_DATE_TAKEN, code='mitra_feed_formula_date_taken')
        row = MitraFeedFormula(
            owner_user_id=owner_user_id,
            unit_id=unit.id,
            effective_from=payload.effective_from,
            name=payload.name or None,
        )
        _apply_sheet(row, payload.raw_materials, payload.medicines)
        await self._repo.add_feed_formula(row)
        await self._db.commit()
        await self._db.refresh(row)
        log.info(
            'mitra_feed_formula_created',
            user_id=str(owner_user_id),
            unit_id=str(unit.id),
            formula_id=str(row.id),
        )
        return FeedFormulaResponse.model_validate(row)

    async def update_feed_formula(
        self,
        owner_user_id: uuid.UUID,
        unit_id: uuid.UUID,
        formula_id: uuid.UUID,
        payload: FeedFormulaUpdate,
    ) -> FeedFormulaResponse:
        unit = await self._require_unit(owner_user_id, unit_id)
        row = await self._require_feed_formula(owner_user_id, unit.id, formula_id)
        given = payload.model_fields_set
        if payload.effective_from is not None and payload.effective_from != row.effective_from:
            clash = await self._repo.get_feed_formula_on(unit.id, payload.effective_from)
            if clash is not None and clash.id != row.id:
                raise ConflictError(_DATE_TAKEN, code='mitra_feed_formula_date_taken')
            row.effective_from = payload.effective_from
        if 'name' in given:
            row.name = payload.name or None
        if payload.raw_materials is not None or payload.medicines is not None:
            raw = payload.raw_materials or [_line(x, 'quantity') for x in row.raw_materials]
            meds = (
                payload.medicines
                if payload.medicines is not None
                else [_line(x, 'quantity') for x in row.medicines]
            )
            _apply_sheet(row, raw, meds)
        await self._db.commit()
        await self._db.refresh(row)
        log.info(
            'mitra_feed_formula_updated',
            user_id=str(owner_user_id),
            unit_id=str(unit.id),
            formula_id=str(row.id),
        )
        return FeedFormulaResponse.model_validate(row)

    async def delete_feed_formula(
        self, owner_user_id: uuid.UUID, unit_id: uuid.UUID, formula_id: uuid.UUID
    ) -> None:
        unit = await self._require_unit(owner_user_id, unit_id)
        row = await self._require_feed_formula(owner_user_id, unit.id, formula_id)
        await self._repo.delete_feed_formula(row)
        await self._db.commit()
        log.info(
            'mitra_feed_formula_deleted',
            user_id=str(owner_user_id),
            unit_id=str(unit.id),
            formula_id=str(formula_id),
        )

    async def unit_feed_cost(
        self, owner_user_id: uuid.UUID, unit_id: uuid.UUID, *, from_date: date, to_date: date
    ) -> FeedCostResponse:
        if to_date < from_date:
            raise AppError('to_date must be on or after from_date', code='mitra_feed_cost_range_invalid')
        if (to_date - from_date).days >= MAX_FEED_COST_SPAN_DAYS:
            raise AppError('Pick a range of one year or less', code='mitra_feed_cost_range_invalid')
        unit = await self._require_unit(owner_user_id, unit_id)
        formulas = await self._repo.list_feed_formulas(unit.id)
        records = await self._repo.list_daily_records_between([unit.id], from_date, to_date)
        cost = shed_feed_cost(
            ((r.record_date, r.data or {}) for r in records.get(unit.id, [])),
            formulas,
            from_date=from_date,
            to_date=to_date,
        )
        current = formula_for_day(formulas, to_date)
        return FeedCostResponse(
            unit_id=unit.id,
            unit_name=unit.name,
            from_date=from_date,
            to_date=to_date,
            formula_id=current.id if current else None,
            formula_effective_from=current.effective_from if current else None,
            feed_rate_per_kg_inr=current.rate_per_kg_inr if current else None,
            feed_kg=cost.feed_kg,
            feed_cost_inr=cost.cost_inr,
            days_with_feed=cost.days_with_feed,
            days_without_formula=cost.days_without_formula,
        )

    async def _require_feed_formula(
        self, owner_user_id: uuid.UUID, unit_id: uuid.UUID, formula_id: uuid.UUID
    ) -> MitraFeedFormula:
        row = await self._repo.get_feed_formula(owner_user_id, unit_id, formula_id)
        if row is None:
            raise NotFoundError('Feed formula not found', code='mitra_feed_formula_not_found')
        return row


def _line(stored: dict, qty_key: str) -> SheetLineIn:
    return SheetLineIn(name=stored['name'], quantity=stored[qty_key], rate_inr=stored['rate_inr'])
