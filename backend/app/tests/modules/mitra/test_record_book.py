from datetime import date
from uuid import uuid4

from app.db.models.mitra import MitraDailyRecord, MitraFarmUnit
from app.modules.mitra.record_book import (
    LAYER_CYCLE_DAYS,
    build_record_book,
    hen_housed_from_unit,
    week_from_age,
)


def _unit(**kwargs: object) -> MitraFarmUnit:
    base = {
        'id': uuid4(),
        'owner_user_id': uuid4(),
        'farm_id': uuid4(),
        'name': 'Shed 1',
        'farm_type': 'layer',
        'contact_phone': '+919767242512',
        'state': 'Maharashtra',
        'district': 'Pune',
        'hatch_date': date(2026, 12, 1),
        'chicks_received': 5000,
        'transport_mortality': 5,
        'birds_placed': 4995,
        'proprietor': 'Test Owner',
    }
    base.update(kwargs)
    return MitraFarmUnit(**base)


def test_hen_housed_transport() -> None:
    unit = _unit()
    assert hen_housed_from_unit(unit) == 4995


def test_scaffold_length_and_live_birds() -> None:
    unit = _unit()
    row = MitraDailyRecord(
        unit_id=unit.id,
        record_date=date(2026, 12, 1),
        data={'opening_birds': 4995, 'mortality': 5, 'feed_kg': 10},
    )
    book = build_record_book(
        farm_id=unit.farm_id,
        farm_name='ganesh',
        unit=unit,
        daily_rows=[row],
        day_from=1,
        day_to=LAYER_CYCLE_DAYS,
    )
    assert len(book['days']) == LAYER_CYCLE_DAYS
    assert book['live_birds'] == 4990
    assert book['weeks'][0]['footer']['total_mortality'] == 5
    assert week_from_age(8) == 2


def test_day_slice_limits_response_rows() -> None:
    unit = _unit()
    book = build_record_book(
        farm_id=unit.farm_id,
        farm_name='ganesh',
        unit=unit,
        daily_rows=[],
        day_from=1,
        day_to=7,
    )
    assert len(book['days']) == 7
    assert len(book['weeks']) == 102
    assert book['slice_day_from'] == 1
    assert book['slice_day_to'] == 7


def test_compute_live_birds_without_full_build() -> None:
    unit = _unit()
    row = MitraDailyRecord(
        unit_id=unit.id,
        record_date=date(2026, 12, 1),
        data={'opening_birds': 4995, 'mortality': 5, 'feed_kg': 10},
    )
    from app.modules.mitra.record_book import compute_live_birds

    assert compute_live_birds(unit, [row]) == 4990


def test_empty_hatch_returns_no_days() -> None:
    unit = _unit(hatch_date=None)
    book = build_record_book(
        farm_id=unit.farm_id,
        farm_name='ganesh',
        unit=unit,
        daily_rows=[],
    )
    assert book['days'] == []
