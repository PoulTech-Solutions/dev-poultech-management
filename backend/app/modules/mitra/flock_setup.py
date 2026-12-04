"""Layer flock registration: one milestone date + birds → derived hatch and record-book start age."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum


class FlockEntryAnchor(StrEnum):
    HATCH = 'hatch'
    GPD = 'gpd'
    PPD = 'ppd'
    HHD = 'hhd'


# Age day on the 714-day cycle when the user enters that milestone (week = week_from_age).
RECORD_BOOK_START_AGE: dict[FlockEntryAnchor, int] = {
    FlockEntryAnchor.HATCH: 1,
    FlockEntryAnchor.GPD: 85,
    FlockEntryAnchor.PPD: 106,
    FlockEntryAnchor.HHD: 127,
}

# Calendar hatch = milestone_date - offset (GPD is day 85 → 84 days after hatch).
HATCH_OFFSET_DAYS: dict[FlockEntryAnchor, int] = {
    FlockEntryAnchor.HATCH: 0,
    FlockEntryAnchor.GPD: 84,
    FlockEntryAnchor.PPD: 105,
    FlockEntryAnchor.HHD: 126,
}


@dataclass(frozen=True, slots=True)
class NormalizedLayerFlock:
    anchor: FlockEntryAnchor
    hatch_date: date
    grower_purchase_date: date | None
    pullet_purchase_date: date | None
    hen_housed_date: date | None
    birds_placed: int
    chicks_received: int
    record_book_start_age_day: int


def record_book_start_for_anchor(anchor: FlockEntryAnchor | str | None) -> int:
    if anchor is None:
        return 1
    try:
        key = FlockEntryAnchor(anchor)
    except ValueError:
        return 1
    return RECORD_BOOK_START_AGE[key]


def normalize_layer_flock_setup(
    *,
    birds_placed: int | None,
    hatch_date: date | None = None,
    grower_purchase_date: date | None = None,
    pullet_purchase_date: date | None = None,
    hen_housed_date: date | None = None,
) -> NormalizedLayerFlock:
    if birds_placed is None or birds_placed < 1:
        raise ValueError('Number of birds is required and must be at least 1')

    candidates: list[tuple[FlockEntryAnchor, date]] = []
    if hatch_date is not None:
        candidates.append((FlockEntryAnchor.HATCH, hatch_date))
    if grower_purchase_date is not None:
        candidates.append((FlockEntryAnchor.GPD, grower_purchase_date))
    if pullet_purchase_date is not None:
        candidates.append((FlockEntryAnchor.PPD, pullet_purchase_date))
    if hen_housed_date is not None:
        candidates.append((FlockEntryAnchor.HHD, hen_housed_date))

    if len(candidates) == 0:
        raise ValueError('Enter exactly one of hatch date, GPD, PPD, or HHD')
    if len(candidates) > 1:
        raise ValueError('Only one of hatch date, GPD, PPD, or HHD may be set')

    anchor, anchor_date = candidates[0]
    offset = HATCH_OFFSET_DAYS[anchor]
    computed_hatch = anchor_date - timedelta(days=offset)

    return NormalizedLayerFlock(
        anchor=anchor,
        hatch_date=computed_hatch,
        grower_purchase_date=anchor_date if anchor is FlockEntryAnchor.GPD else None,
        pullet_purchase_date=anchor_date if anchor is FlockEntryAnchor.PPD else None,
        hen_housed_date=anchor_date if anchor is FlockEntryAnchor.HHD else None,
        birds_placed=birds_placed,
        chicks_received=birds_placed,
        record_book_start_age_day=RECORD_BOOK_START_AGE[anchor],
    )


def age_day_for_record_date(hatch: date, record_date: date) -> int:
    return (record_date - hatch).days + 1


def min_record_age_day_for_unit(unit) -> int:
    from app.modules.mitra.constants import FarmUnitType

    if unit.farm_type != FarmUnitType.LAYER.value or unit.hatch_date is None:
        return 1
    return record_book_start_for_anchor(unit.flock_entry_anchor)


def assert_daily_record_date_allowed(unit, record_date: date) -> None:
    from app.core.exceptions import AppError
    from app.modules.mitra.constants import FarmUnitType

    if unit.farm_type != FarmUnitType.LAYER.value or unit.hatch_date is None:
        return
    min_age = min_record_age_day_for_unit(unit)
    if min_age <= 1:
        return
    age = age_day_for_record_date(unit.hatch_date, record_date)
    if age < min_age:
        raise AppError(
            'Daily records cannot be before your flock entry week',
            code='mitra_record_before_flock_start',
        )


def apply_normalized_flock_to_unit(unit, flock: NormalizedLayerFlock) -> None:
    unit.flock_entry_anchor = flock.anchor.value
    unit.hatch_date = flock.hatch_date
    unit.grower_purchase_date = flock.grower_purchase_date
    unit.pullet_purchase_date = flock.pullet_purchase_date
    unit.hen_housed_date = flock.hen_housed_date
    unit.birds_placed = flock.birds_placed
    unit.chicks_received = flock.chicks_received
    unit.transport_mortality = 0
