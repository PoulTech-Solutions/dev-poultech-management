"""Sellable stock replay from flock daily records and billing sales."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app.db.models.mitra import MitraBillingSale, MitraDailyRecord, MitraFarmUnit
from app.modules.mitra.bill_calc import infer_bill_kind_from_sale, quantity_to_stock_units

LAYER_CYCLE_DAYS = 714


def record_date_for_age(hatch: date, age_days: int) -> date:
    return hatch + timedelta(days=age_days - 1)


@dataclass
class InventoryState:
    culls_stock: int = 0
    eggs_available: int = 0


def _num(data: dict, key: str) -> int:
    raw = data.get(key)
    if raw is None:
        return 0
    try:
        return int(float(raw))
    except (TypeError, ValueError):
        return 0


def good_eggs_produced(data: dict) -> int:
    if data.get('good_eggs') is not None:
        return _num(data, 'good_eggs')
    if data.get('egg_numbers') is not None:
        return _num(data, 'egg_numbers')
    return 0


def _apply_sale(state: InventoryState, row: MitraBillingSale) -> None:
    kind = infer_bill_kind_from_sale(
        bill_kind=row.bill_kind, qty_unit=row.qty_unit, item=row.item
    )
    if kind not in ('eggs', 'culls'):
        return
    try:
        units = quantity_to_stock_units(
            kind=kind, quantity=Decimal(str(row.quantity)), qty_unit=row.qty_unit
        )
    except ValueError:
        return
    if kind == 'eggs':
        state.eggs_available -= units
    else:
        state.culls_stock -= units


def replay_inventory(
    *,
    unit: MitraFarmUnit,
    daily_rows: list[MitraDailyRecord],
    sales_rows: list[MitraBillingSale],
) -> InventoryState:
    """Rebuild sellable eggs and culls from flock dailies minus all billing lines."""
    hatch = unit.hatch_date
    if hatch is None:
        return InventoryState()

    cycle_end = record_date_for_age(hatch, LAYER_CYCLE_DAYS)
    state = InventoryState()

    for row in daily_rows:
        if row.record_date < hatch or row.record_date > cycle_end:
            continue
        data = row.data or {}
        state.culls_stock += _num(data, 'culls_removed')
        state.eggs_available += good_eggs_produced(data)

    for row in sales_rows:
        if getattr(row, 'voided_at', None) is not None:
            continue
        _apply_sale(state, row)

    return state
