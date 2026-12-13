from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.modules.mitra.constants import FarmUnitType
from app.modules.mitra.record_schemas import validate_daily_data, validate_hatchery_batch


def test_broiler_daily_rejects_unknown_keys() -> None:
    with pytest.raises(ValidationError):
        validate_daily_data(FarmUnitType.BROILER, {'fcr': 1.2, 'not_a_column': 1})


def test_hatchery_batch_requires_batch_code() -> None:
    with pytest.raises(ValidationError):
        validate_hatchery_batch({'eggs_set': 100})


def test_layer_accepts_egg_fields() -> None:
    data = validate_daily_data(FarmUnitType.LAYER, {'egg_numbers': 500, 'lay_percent': 88.5})
    assert data['egg_numbers'] == 500


def test_blank_counts_save_as_zero_and_closing_follows_mortality() -> None:
    data = validate_daily_data(FarmUnitType.LAYER, {'opening_birds': 100})
    assert data['mortality'] == 0
    assert data['feed_kg'] == 0.0
    assert data['closing_birds'] == 100
    assert data['good_eggs'] is None
    assert data['egg_numbers'] is None


def test_mortality_cannot_exceed_opening_flock() -> None:
    with pytest.raises(ValueError, match='Mortality cannot be greater than flock size'):
        validate_daily_data(FarmUnitType.LAYER, {'opening_birds': 10, 'mortality': 11})


def test_good_eggs_and_breakage_set_trays_and_hd() -> None:
    data = validate_daily_data(
        FarmUnitType.LAYER,
        {'opening_birds': 100, 'good_eggs': 60, 'broken_eggs': 0},
    )
    assert data['egg_numbers'] == 60
    assert data['egg_trays'] == 2.0
    assert data['lay_percent'] == 60.0
