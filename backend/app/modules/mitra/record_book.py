"""Layer flock record book: 714-day scaffold, flock chain, week footers (PDF-aligned)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from app.db.models.mitra import MitraDailyRecord, MitraFarmUnit
from app.modules.mitra.flock_setup import record_book_start_for_anchor

LAYER_CYCLE_DAYS = 714
LAYER_CYCLE_WEEKS = 102
RECORD_BOOK_MAX_DAY_SPAN = 35


PHASE_BANDS: list[tuple[str, int, int | None]] = [
    ('growing', 1, 17),
    ('pre_layer_phase1', 18, 34),
    ('phase2', 35, 70),
    ('phase3', 71, 102),
]


def week_from_age(age_days: int) -> int:
    return max(1, min(LAYER_CYCLE_WEEKS, (max(1, age_days) + 6) // 7))


def phase_for_week(week_no: int) -> str:
    for phase_id, start, end in PHASE_BANDS:
        if week_no >= start and (end is None or week_no <= end):
            return phase_id
    return 'phase3'


def record_date_for_age(hatch: date, age_days: int) -> date:
    return hatch + timedelta(days=age_days - 1)


def day_range_for_week(week_no: int) -> tuple[int, int]:
    day_from = (week_no - 1) * 7 + 1
    day_to = min(week_no * 7, LAYER_CYCLE_DAYS)
    return day_from, day_to


def hen_housed_from_unit(unit: MitraFarmUnit) -> int:
    chicks = unit.chicks_received if unit.chicks_received is not None else unit.birds_placed
    transport = unit.transport_mortality or 0
    if unit.birds_placed is not None and unit.chicks_received is None:
        return max(0, int(unit.birds_placed))
    return max(0, int(chicks or 0) - int(transport))


def daily_by_date(rows: list[MitraDailyRecord]) -> dict[date, MitraDailyRecord]:
    out: dict[date, MitraDailyRecord] = {}
    for row in rows:
        out[row.record_date] = row
    return out


def _num(data: dict[str, Any], key: str, default: float | int = 0) -> float:
    raw = data.get(key)
    if raw is None:
        return float(default)
    try:
        return float(raw)
    except (TypeError, ValueError):
        return float(default)


def removed_birds(data: dict[str, Any]) -> int:
    """Birds that left the flock on a day: deaths plus culls."""
    return int(_num(data, 'mortality')) + int(_num(data, 'culls_removed'))


def feed_per_bird_g(feed_kg: float, flock: int) -> float:
    if flock <= 0 or feed_kg <= 0:
        return 0.0
    return round((feed_kg * 1000) / flock, 4)


def lay_percent(eggs: float, flock: int) -> float:
    if flock <= 0 or eggs <= 0:
        return 0.0
    return round((eggs / flock) * 100, 4)


@dataclass(frozen=True)
class LayerStdWeek:
    std_feed_g: float
    std_bwt_g: float
    std_prod_pct: float


def layer_std_for_week(week_no: int) -> LayerStdWeek:
    """PDF workbook reference curves (interpolated by week band)."""
    if week_no <= 17:
        return LayerStdWeek(std_feed_g=10 + week_no * 1.2, std_bwt_g=70 + week_no * 8, std_prod_pct=0.0)
    if week_no <= 34:
        prod = 3.0 + (week_no - 18) * 2.5
        feed = 80 + (week_no - 17) * 1.5
        return LayerStdWeek(std_feed_g=feed, std_bwt_g=1250, std_prod_pct=prod)
    if week_no <= 70:
        return LayerStdWeek(std_feed_g=110, std_bwt_g=1635, std_prod_pct=96.7 - (week_no - 35) * 0.15)
    return LayerStdWeek(std_feed_g=110, std_bwt_g=1667, std_prod_pct=max(81.0, 88.6 - (week_no - 71) * 0.12))


def _build_day_row(
    *,
    hatch: date,
    age: int,
    week_no: int,
    phase_id: str,
    saved: MitraDailyRecord | None,
    data: dict[str, Any],
    opening: int,
    mortality: int,
    closing: int,
) -> dict[str, Any]:
    feed_kg = _num(data, 'feed_kg')
    egg_numbers = int(_num(data, 'egg_numbers')) if data.get('egg_numbers') is not None else None
    egg_trays = _num(data, 'egg_trays') if data.get('egg_trays') is not None else None
    # Ratios follow the computed flock; stored copies may date from a wrong flock size.
    fpb = feed_per_bird_g(feed_kg, opening) if feed_kg > 0 else _num(data, 'feed_g_per_bird')
    if egg_numbers:
        lp = lay_percent(float(egg_numbers), opening)
    elif data.get('lay_percent') is not None:
        lp = _num(data, 'lay_percent')
    else:
        lp = 0.0 if egg_numbers is not None else None
    rec_date = record_date_for_age(hatch, age)
    return {
        'record_date': rec_date.isoformat(),
        'age_days': age,
        'week_no': week_no,
        'phase_id': phase_id,
        'opening_birds': opening,
        'mortality': mortality,
        'closing_birds': closing,
        'feed_kg': feed_kg if saved else None,
        'feed_g_per_bird': fpb if saved or feed_kg else None,
        'egg_numbers': egg_numbers,
        'egg_trays': egg_trays,
        'lay_percent': lp,
        'record_id': str(saved.id) if saved else None,
        'filled': saved is not None,
        'remarks': data.get('remarks') if saved else None,
        'culls_removed': (
            int(_num(data, 'culls_removed')) if saved and data.get('culls_removed') is not None else None
        ),
        'good_eggs': (
            int(_num(data, 'good_eggs')) if saved and data.get('good_eggs') is not None else None
        ),
        'broken_eggs': (
            int(_num(data, 'broken_eggs')) if saved and data.get('broken_eggs') is not None else None
        ),
        'operations_vaccination': data.get('operations_vaccination') if saved else None,
        'medication': data.get('medication') if saved else None,
    }


def _weeks_from_buckets(
    week_buckets: dict[int, list[dict[str, Any]]],
    *,
    hen_housed: int,
) -> list[dict[str, Any]]:
    weeks_out: list[dict[str, Any]] = []
    running_mortality = 0
    running_culls = 0
    for week_no in range(1, LAYER_CYCLE_WEEKS + 1):
        week_days = week_buckets.get(week_no)
        if not week_days:
            continue
        sum_mort = sum(int(d['mortality']) for d in week_days)
        running_mortality += sum_mort
        sum_culls = sum(int(d['culls_removed']) for d in week_days if d.get('culls_removed') is not None)
        running_culls += sum_culls
        sum_feed = sum(float(d['feed_kg'] or 0) for d in week_days)
        filled_egg_days = [d for d in week_days if d['filled'] and d.get('egg_numbers') is not None]
        sum_eggs = sum(int(d['egg_numbers'] or 0) for d in filled_egg_days)
        sum_birds = sum(int(d['opening_birds'] or 0) for d in filled_egg_days)
        avg_fpb_vals = [
            float(d['feed_g_per_bird'] or 0) for d in week_days if d['filled'] and d['feed_g_per_bird']
        ]
        avg_fpb = round(sum(avg_fpb_vals) / len(avg_fpb_vals), 4) if avg_fpb_vals else 0.0
        actual = round(sum_eggs / sum_birds * 100, 4) if week_no >= 18 and sum_birds else None
        avg_lay = actual if actual is not None else 0.0
        ending_flock = week_days[-1]['closing_birds']
        std = layer_std_for_week(week_no)
        hhp = round(sum_mort / max(1, week_days[0]['opening_birds']) * 100, 4)
        # ECM is early chick mortality: chicks dead on age days 1-7. Later weeks stay 0.
        ecm = (
            float(sum(int(d['mortality']) for d in week_days if 1 <= int(d['age_days']) <= 7))
            if week_no == 1
            else 0.0
        )
        hhe = (
            round(sum_eggs / hen_housed * 100, 4) if week_no >= 18 and hen_housed > 0 and sum_eggs else None
        )
        weeks_out.append(
            {
                'week_no': week_no,
                'label': f'{week_no} week',
                'phase_id': week_days[0]['phase_id'],
                'day_from': week_days[0]['age_days'],
                'day_to': week_days[-1]['age_days'],
                'footer': {
                    'ending_flock': ending_flock,
                    'total_mortality': sum_mort,
                    'total_culls': sum_culls,
                    'cumulative_mortality': running_mortality,
                    'cumulative_culls': running_culls,
                    'total_feed_kg': round(sum_feed, 4),
                    'avg_feed_per_bird_g': avg_fpb,
                    'total_egg_numbers': sum_eggs,
                    'avg_lay_percent': avg_lay,
                    'hhp_percent': hhp,
                    'ecm': ecm,
                    'hhe_percent': hhe,
                    'actual_prod_percent': actual,
                    'std_feed_g': std.std_feed_g,
                    'std_bwt_g': std.std_bwt_g,
                    'std_prod_percent': std.std_prod_pct if week_no >= 18 else 0.0,
                },
            }
        )
    return weeks_out


def compute_live_birds(unit: MitraFarmUnit, daily_rows: list[MitraDailyRecord]) -> int:
    hen = hen_housed_from_unit(unit)
    hatch = unit.hatch_date
    if hatch is None:
        counted = daily_rows
    else:
        last = record_date_for_age(hatch, LAYER_CYCLE_DAYS)
        counted = [row for row in daily_rows if hatch <= row.record_date <= last]
    return max(0, hen - sum(removed_birds(row.data or {}) for row in counted))


def build_record_book(
    *,
    farm_id: uuid.UUID,
    farm_name: str,
    unit: MitraFarmUnit,
    daily_rows: list[MitraDailyRecord],
    include_days: bool = True,
    include_weeks: bool = True,
    day_from: int = 1,
    day_to: int = LAYER_CYCLE_DAYS,
) -> dict[str, Any]:
    if day_from > day_to:
        day_from, day_to = day_to, day_from

    meta: dict[str, Any] = {
        'farm_id': str(farm_id),
        'farm_name': farm_name,
        'unit_id': str(unit.id),
        'shed_name': unit.name,
        'farm_type': unit.farm_type,
        'cycle_days': LAYER_CYCLE_DAYS,
        'cycle_weeks': LAYER_CYCLE_WEEKS,
        'chicks_received': unit.chicks_received,
        'transport_mortality': unit.transport_mortality or 0,
        'hen_housed': hen_housed_from_unit(unit),
        'proprietor': unit.proprietor,
        'grower_purchase_date': (
            unit.grower_purchase_date.isoformat() if unit.grower_purchase_date else None
        ),
        'pullet_purchase_date': (
            unit.pullet_purchase_date.isoformat() if unit.pullet_purchase_date else None
        ),
        'hen_housed_date': unit.hen_housed_date.isoformat() if unit.hen_housed_date else None,
        'flock_entry_anchor': unit.flock_entry_anchor,
        'record_book_start_age_day': record_book_start_for_anchor(unit.flock_entry_anchor),
    }

    if unit.hatch_date is None:
        return {
            **meta,
            'hatch_date': None,
            'live_birds': hen_housed_from_unit(unit),
            'slice_day_from': None,
            'slice_day_to': None,
            'days': [],
            'weeks': [],
        }

    hatch = unit.hatch_date
    hen = hen_housed_from_unit(unit)
    by_date = daily_by_date(daily_rows)
    days_out: list[dict[str, Any]] = []
    week_buckets: dict[int, list[dict[str, Any]]] = defaultdict(list)
    prev_closing = hen

    for age in range(1, LAYER_CYCLE_DAYS + 1):
        rec_date = record_date_for_age(hatch, age)
        week_no = week_from_age(age)
        phase_id = phase_for_week(week_no)
        saved = by_date.get(rec_date)
        data = (saved.data or {}) if saved else {}
        mortality = int(_num(data, 'mortality'))
        # Always carried forward. A stored opening_birds is only a snapshot from save time.
        opening = prev_closing
        closing = max(0, opening - removed_birds(data))
        prev_closing = closing
        row = _build_day_row(
            hatch=hatch,
            age=age,
            week_no=week_no,
            phase_id=phase_id,
            saved=saved,
            data=data,
            opening=opening,
            mortality=mortality,
            closing=closing,
        )
        if include_weeks:
            week_buckets[week_no].append(row)
        if include_days and day_from <= age <= day_to:
            days_out.append(row)

    live_birds = prev_closing
    weeks_out = _weeks_from_buckets(week_buckets, hen_housed=hen) if include_weeks else []

    return {
        **meta,
        'hatch_date': hatch.isoformat(),
        'chicks_received': unit.chicks_received if unit.chicks_received is not None else unit.birds_placed,
        'live_birds': live_birds,
        'slice_day_from': day_from if include_days else None,
        'slice_day_to': day_to if include_days else None,
        'days': days_out,
        'weeks': weeks_out,
    }
