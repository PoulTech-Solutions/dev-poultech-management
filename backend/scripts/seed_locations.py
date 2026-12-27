"""Seed all-India states, districts, talukas and pincodes. Safe to run any number of times.

  python -m scripts.seed_locations              # load / refresh everything
  python -m scripts.seed_locations --if-needed  # only when this database is missing rows

Uses DATABASE_URL, so it works on any environment after `alembic upgrade head`.
The data ships with the code in data/india_locations.csv.gz (see build_location_seed).
Existing rows are updated in place; nothing is deleted.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import gzip
import sys
from collections import Counter, defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

SEED_FILE = BASE_DIR / 'data' / 'india_locations.csv.gz'
COLUMNS = ('pincode', 'state', 'district', 'taluk', 'name', 'office_type')
# Any constant works; it only has to be the same for every seeder run.
_LOCK_ID = 7_310_442

OfficeRow = tuple[str, str, str, str | None, str, str | None]
PinRow = tuple[str, str, str, str | None]


def load_offices(path: Path = SEED_FILE) -> list[OfficeRow]:
    with gzip.open(path, 'rt', encoding='utf-8', newline='') as handle:
        reader = csv.reader(handle)
        if tuple(next(reader)) != COLUMNS:
            raise SystemExit(f'{path.name}: unexpected header')
        return [(r[0], r[1], r[2], r[3] or None, r[4], r[5] or None) for r in reader]


def pincodes_from_offices(offices: list[OfficeRow]) -> list[PinRow]:
    """One main state / district / taluka per pincode: where most of its offices are."""
    places: dict[str, Counter[tuple[str, str]]] = defaultdict(Counter)
    taluks: dict[tuple[str, str, str], Counter[str]] = defaultdict(Counter)
    for pin, state, district, taluk, _, _ in offices:
        places[pin][(state, district)] += 1
        if taluk:
            taluks[(pin, state, district)][taluk] += 1
    rows: list[PinRow] = []
    for pin, options in sorted(places.items()):
        state, district = min(options, key=lambda place: (-options[place], place))
        names = taluks.get((pin, state, district))
        taluk = min(names, key=lambda name: (-names[name], name)) if names else None
        rows.append((pin, state, district, taluk))
    return rows


async def write_locations(conn: AsyncConnection, offices: list[OfficeRow], pins: list[PinRow]) -> None:
    """COPY into temp tables, then upsert. The caller owns the transaction."""
    await conn.execute(text('SELECT pg_advisory_xact_lock(:id)'), {'id': _LOCK_ID})
    await conn.execute(
        text(
            'CREATE TEMP TABLE seed_pins (pincode text, state text, district text, tehsil text) ON COMMIT DROP'
        )
    )
    await conn.execute(
        text(
            'CREATE TEMP TABLE seed_offices (pincode text, state text, district text, taluk text, '
            'name text, office_type text) ON COMMIT DROP'
        )
    )
    raw = (await conn.get_raw_connection()).driver_connection
    assert raw is not None
    await raw.copy_records_to_table('seed_pins', records=pins)
    await raw.copy_records_to_table('seed_offices', records=offices)
    await conn.execute(
        text(
            """
            INSERT INTO geo_pincodes (pincode, state, district, tehsil)
            SELECT pincode, state, district, tehsil FROM seed_pins
            ON CONFLICT (pincode) DO UPDATE
            SET state = excluded.state, district = excluded.district, tehsil = excluded.tehsil
            """
        )
    )
    await conn.execute(
        text(
            """
            INSERT INTO geo_offices (id, pincode, state, district, taluk, name, office_type)
            SELECT gen_random_uuid(), pincode, state, district, taluk, name, office_type FROM seed_offices
            ON CONFLICT ON CONSTRAINT uq_geo_offices_pincode_name DO UPDATE
            SET state = excluded.state, district = excluded.district,
                taluk = excluded.taluk, office_type = excluded.office_type
            """
        )
    )


async def _is_loaded(conn: AsyncConnection, offices: int, pins: int) -> bool:
    row = (
        await conn.execute(
            text(
                'SELECT (SELECT count(*) FROM geo_pincodes), '
                '(SELECT count(*) FROM geo_offices WHERE district IS NOT NULL)'
            )
        )
    ).one()
    return row[0] >= pins and row[1] >= offices


async def clear_geo_cache() -> int:
    """Drop cached lists and pincodes so the API serves the new rows at once."""
    from app.core.redis_conn import close_redis, get_redis

    redis = get_redis()
    removed = 0
    try:
        async for key in redis.scan_iter(match='geo:*', count=500):
            removed += await redis.delete(key)
    finally:
        await close_redis()
    return removed


async def run(*, if_needed: bool = False) -> int:
    from app.db.session import engine

    offices = load_offices()
    pins = pincodes_from_offices(offices)
    try:
        async with engine.begin() as conn:
            if if_needed and await _is_loaded(conn, len(offices), len(pins)):
                print('Locations already loaded, nothing to do')
                return 0
            await write_locations(conn, offices, pins)
    finally:
        await engine.dispose()
    states = len({p[1] for p in pins})
    districts = len({(o[1], o[2]) for o in offices})
    taluks = len({(o[1], o[2], o[3]) for o in offices if o[3]})
    print(
        f'Locations loaded: {states} states/UTs, {districts} districts, {taluks} talukas, '
        f'{len(pins)} pincodes, {len(offices)} post offices'
    )
    try:
        print(f'Cleared {await clear_geo_cache()} cached location key(s)')
    except Exception as exc:
        # The rows are saved; stale lists expire on their own within a day.
        print(f'Location cache not cleared: {type(exc).__name__}', file=sys.stderr)
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description='Seed all-India location data')
    parser.add_argument('--if-needed', action='store_true', help='Skip when the data is already loaded')
    raise SystemExit(asyncio.run(run(if_needed=parser.parse_args().if_needed)))


if __name__ == '__main__':
    main()
