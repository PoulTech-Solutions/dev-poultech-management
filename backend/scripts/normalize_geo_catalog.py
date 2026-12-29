"""Normalize trimmed state/district/tehsil on geo_pincodes and clear catalog cache.

Run after import (or on deploy) so API lists match canonical labels:

    docker compose exec api python -m scripts.normalize_geo_catalog
"""

from __future__ import annotations

import asyncio

from sqlalchemy import select

from app.db.models.geo import GeoOffice, GeoPincode
from app.db.session import SessionLocal
from app.modules.geo.names import normalize_area_label


async def _run() -> int:
    updated_pins = 0
    updated_offices = 0
    async with SessionLocal() as db:
        pins = list((await db.execute(select(GeoPincode))).scalars().all())
        for row in pins:
            state = normalize_area_label(row.state)
            district = normalize_area_label(row.district)
            tehsil = normalize_area_label(row.tehsil)
            changed = False
            if state and state != row.state:
                row.state = state
                changed = True
            if district and district != row.district:
                row.district = district
                changed = True
            if tehsil != row.tehsil:
                row.tehsil = tehsil
                changed = True
            if changed:
                updated_pins += 1
        offices = list((await db.execute(select(GeoOffice))).scalars().all())
        for row in offices:
            taluk = normalize_area_label(row.taluk)
            if taluk != row.taluk:
                row.taluk = taluk
                updated_offices += 1
        await db.commit()
    print(f'Normalized {updated_pins} pincode row(s), {updated_offices} office taluk row(s)')

    from scripts.import_india_pincodes import _clear_geo_catalog_cache

    await _clear_geo_catalog_cache()
    return 0


def main() -> None:
    raise SystemExit(asyncio.run(_run()))


if __name__ == '__main__':
    main()
