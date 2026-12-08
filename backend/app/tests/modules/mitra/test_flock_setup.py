from __future__ import annotations

from datetime import date

import pytest

from app.modules.mitra.api_dates import parse_required_date
from app.modules.mitra.flock_setup import (
    FlockEntryAnchor,
    normalize_layer_flock_setup,
    record_book_start_for_anchor,
)
from app.modules.mitra.record_book import week_from_age


def test_normalize_hatch_anchor() -> None:
    flock = normalize_layer_flock_setup(birds_placed=100, hatch_date=date(2026, 1, 1))
    assert flock.anchor is FlockEntryAnchor.HATCH
    assert flock.hatch_date == date(2026, 1, 1)
    assert flock.record_book_start_age_day == 1
    assert week_from_age(1) == 1


def test_normalize_gpd_derives_hatch_and_week_13() -> None:
    gpd = date(2026, 3, 26)  # 84 days after 2026-01-01
    flock = normalize_layer_flock_setup(birds_placed=100, grower_purchase_date=gpd)
    assert flock.anchor is FlockEntryAnchor.GPD
    assert flock.hatch_date == date(2026, 1, 1)
    assert flock.record_book_start_age_day == 85
    assert week_from_age(85) == 13


def test_normalize_ppd_week_16() -> None:
    ppd = date(2026, 4, 16)
    flock = normalize_layer_flock_setup(birds_placed=50, pullet_purchase_date=ppd)
    assert flock.record_book_start_age_day == 106
    assert week_from_age(106) == 16


def test_normalize_hhd_week_19() -> None:
    hhd = date(2026, 5, 7)
    flock = normalize_layer_flock_setup(birds_placed=50, hen_housed_date=hhd)
    assert flock.record_book_start_age_day == 127
    assert week_from_age(127) == 19


def test_requires_one_date() -> None:
    with pytest.raises(ValueError, match='exactly one'):
        normalize_layer_flock_setup(birds_placed=10)
    with pytest.raises(ValueError, match='Only one'):
        normalize_layer_flock_setup(
            birds_placed=10,
            hatch_date=date(2026, 1, 1),
            grower_purchase_date=date(2026, 4, 1),
        )


def test_record_book_start_default() -> None:
    assert record_book_start_for_anchor(None) == 1
    assert record_book_start_for_anchor('ppd') == 106


def test_assert_daily_before_gpd_entry_blocked() -> None:
    from types import SimpleNamespace

    import pytest

    from app.core.exceptions import AppError
    from app.modules.mitra.flock_setup import assert_daily_record_date_allowed

    unit = SimpleNamespace(
        farm_type='layer',
        hatch_date=date(2026, 1, 1),
        flock_entry_anchor='gpd',
    )
    with pytest.raises(AppError) as exc:
        assert_daily_record_date_allowed(unit, date(2026, 1, 10))
    assert exc.value.code == 'mitra_record_before_flock_start'
    assert_daily_record_date_allowed(unit, date(2026, 4, 1))


def test_api_date_accepts_dmy_and_iso() -> None:
    assert parse_required_date('20/11/2026') == date(2026, 11, 20)
    assert parse_required_date('2026-11-20') == date(2026, 11, 20)
