from datetime import date
from uuid import uuid4

from app.db.models.mitra import MitraDailyRecord, MitraFarmUnit
from app.modules.mitra.record_book import (
    LAYER_CYCLE_DAYS,
    build_record_book,
    hen_housed_from_unit,
    phase_for_week,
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


def test_phase3_starts_week_71() -> None:
    assert phase_for_week(70) == 'phase2'
    assert phase_for_week(71) == 'phase3'
    assert phase_for_week(102) == 'phase3'


def test_week_footer_ecm_only_week_one_and_cumulative() -> None:
    unit = _unit()
    rows = [
        MitraDailyRecord(
            unit_id=unit.id,
            record_date=date(2026, 12, 1),
            data={'opening_birds': 4995, 'mortality': 5, 'feed_kg': 10},
        ),
        MitraDailyRecord(
            unit_id=unit.id,
            record_date=date(2026, 12, 3),
            data={'opening_birds': 4990, 'mortality': 2, 'feed_kg': 10},
        ),
        MitraDailyRecord(
            unit_id=unit.id,
            record_date=date(2026, 12, 8),
            data={'opening_birds': 4988, 'mortality': 3, 'feed_kg': 12},
        ),
    ]
    book = build_record_book(
        farm_id=unit.farm_id,
        farm_name='ganesh',
        unit=unit,
        daily_rows=rows,
        day_from=1,
        day_to=14,
    )
    week1 = book['weeks'][0]['footer']
    week2 = book['weeks'][1]['footer']
    week18 = book['weeks'][17]
    assert week1['ecm'] == 7.0
    assert week1['cumulative_mortality'] == 7
    assert week1['total_culls'] == 0
    assert week1['cumulative_culls'] == 0
    assert week1['hhe_percent'] is None
    assert week1['std_prod_percent'] == 0.0
    assert week2['cumulative_mortality'] == 10
    assert week2['total_culls'] == 0
    assert week2['cumulative_culls'] == 0
    assert week2['ecm'] == 0.0
    assert week18['week_no'] == 18
    assert week18['phase_id'] == 'pre_layer_phase1'
    assert week18['footer']['std_prod_percent'] > 0
    assert book['weeks'][69]['phase_id'] == 'phase2'
    assert book['weeks'][70]['phase_id'] == 'phase3'


def test_saved_day_keeps_culls_ops_and_medication() -> None:
    unit = _unit()
    row = MitraDailyRecord(
        unit_id=unit.id,
        record_date=date(2026, 12, 2),
        data={
            'opening_birds': 9990,
            'mortality': 20,
            'feed_kg': 30,
            'culls_removed': 12,
            'operations_vaccination': 'saline',
            'medication': 'sodium',
            'remarks': 'done',
        },
    )
    book = build_record_book(
        farm_id=unit.farm_id,
        farm_name='ganesh',
        unit=unit,
        daily_rows=[row],
        day_from=2,
        day_to=2,
    )
    day = book['days'][0]
    assert day['filled'] is True
    assert day['culls_removed'] == 12
    assert day['operations_vaccination'] == 'saline'
    assert day['medication'] == 'sodium'
    assert day['remarks'] == 'done'


def test_empty_hatch_returns_no_days() -> None:
    unit = _unit(hatch_date=None)
    book = build_record_book(
        farm_id=unit.farm_id,
        farm_name='ganesh',
        unit=unit,
        daily_rows=[],
    )
    assert book['days'] == []


