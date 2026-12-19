"""Flock size carries forward day to day: opening - mortality - culls."""

from datetime import date, timedelta
from uuid import uuid4

from app.db.models.mitra import MitraDailyRecord, MitraFarmUnit
from app.modules.mitra.record_book import build_record_book, compute_live_birds

PLACEMENT = 11750
HATCH = date(2025, 10, 4)

# Days 1-5 total 316 (the reported day 6 opening is 11434); their split is illustrative.
WEEK_1 = [60, 65, 63, 64, 64, 53, 37]
WEEK_2 = [9, 11, 2, 8, 25, 15, 4]


def _unit() -> MitraFarmUnit:
    return MitraFarmUnit(
        id=uuid4(), owner_user_id=uuid4(), farm_id=uuid4(), name='Shed 1', farm_type='layer',
        hatch_date=HATCH, chicks_received=PLACEMENT, transport_mortality=0, birds_placed=PLACEMENT,
    )


def _row(unit: MitraFarmUnit, age: int, **data: object) -> MitraDailyRecord:
    return MitraDailyRecord(
        id=uuid4(), unit_id=unit.id, record_date=HATCH + timedelta(days=age - 1), data=data
    )


def _book(unit: MitraFarmUnit, rows: list[MitraDailyRecord]) -> dict:
    return build_record_book(
        farm_id=unit.farm_id, farm_name='f', unit=unit, daily_rows=rows, day_from=1, day_to=28
    )


def test_stale_saved_flock_size_is_ignored() -> None:
    unit = _unit()
    rows = [
        _row(
            unit,
            age,
            mortality=dead,
            feed_kg=0 if age == 1 else 120,
            # Day 7 onward was saved with the wrong size, as reported.
            **({'opening_birds': PLACEMENT} if age == 7 else {}),
            **({'opening_birds': 11713, 'feed_g_per_bird': 1.0} if age > 7 else {}),
        )
        for age, dead in enumerate(WEEK_1 + WEEK_2, start=1)
    ]
    book = _book(unit, rows)
    days = {d['age_days']: d for d in book['days']}
    week_1, week_2 = book['weeks'][0]['footer'], book['weeks'][1]['footer']

    assert days[1]['opening_birds'] == PLACEMENT
    assert days[7]['opening_birds'] == 11381
    assert week_1['ending_flock'] == 11344
    assert [days[age]['opening_birds'] for age in range(8, 15)] == [
        11344, 11335, 11324, 11322, 11314, 11289, 11274,
    ]
    assert week_2['ending_flock'] == 11270
    assert week_2['cumulative_mortality'] == 480
    assert days[8]['feed_g_per_bird'] == round(120 * 1000 / 11344, 4)
    # The day without feed is left out of the average.
    fed = [days[age]['feed_g_per_bird'] for age in range(2, 8)]
    assert week_1['avg_feed_per_bird_g'] == round(sum(fed) / len(fed), 4)
    # Weeks without entries keep carrying the same flock.
    assert book['weeks'][2]['footer']['ending_flock'] == 11270
    assert days[28]['opening_birds'] == 11270
    assert book['live_birds'] == compute_live_birds(unit, rows) == PLACEMENT - 480


def test_culls_reduce_the_flock() -> None:
    unit = _unit()
    rows = [
        _row(unit, 1, mortality=10, culls_removed=5),
        _row(unit, 15, mortality=1, culls_removed=2),
    ]
    book = _book(unit, rows)
    days = {d['age_days']: d for d in book['days']}

    assert days[2]['opening_birds'] == PLACEMENT - 15
    assert days[16]['opening_birds'] == PLACEMENT - 18
    assert book['weeks'][2]['footer']['ending_flock'] == PLACEMENT - 18
    assert book['live_birds'] == compute_live_birds(unit, rows) == PLACEMENT - 18
    w1 = book['weeks'][0]['footer']
    assert w1['total_culls'] == 5
    assert w1['cumulative_culls'] == 5
    w3 = next(w for w in book['weeks'] if w['week_no'] == 3)
    assert w3['footer']['total_culls'] == 2
    assert w3['footer']['cumulative_culls'] == 7
    assert (w1['total_mortality'], w3['footer']['cumulative_mortality']) == (10, 11)
    # Placement - cumulative mortality - cumulative culls = ending flock.
    f3 = w3['footer']
    assert PLACEMENT - f3['cumulative_mortality'] - f3['cumulative_culls'] == f3['ending_flock']


def test_week_footer_tracks_culls_totals() -> None:
    unit = _unit()
    rows = [
        _row(unit, 1, mortality=10, culls_removed=10),
        _row(unit, 8, mortality=0, culls_removed=5),
    ]
    book = _book(unit, rows)
    w1, w2 = book['weeks'][0]['footer'], book['weeks'][1]['footer']
    assert w1['total_culls'] == 10
    assert w1['cumulative_culls'] == 10
    assert w2['total_culls'] == 5
    assert w2['cumulative_culls'] == 15


def test_mortality_plus_culls_cannot_exceed_flock() -> None:
    import pytest

    from app.modules.mitra.constants import FarmUnitType
    from app.modules.mitra.record_schemas import validate_daily_data

    ok = validate_daily_data(
        FarmUnitType.LAYER, {'opening_birds': 100, 'mortality': 60, 'culls_removed': 40}
    )
    assert ok['closing_birds'] == 0
    with pytest.raises(ValueError, match='plus culls'):
        validate_daily_data(FarmUnitType.LAYER, {'opening_birds': 100, 'mortality': 60, 'culls_removed': 41})
