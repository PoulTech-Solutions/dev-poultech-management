from __future__ import annotations

import re

from sqlalchemy import func, or_, select, union
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.geo import GeoOffice, GeoPincode
from app.modules.geo.names import junk_labels_for_sql, normalize_area_label, pick_canonical_labels


class GeoRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    @staticmethod
    def _state_equals(column, value: str):
        needle = value.strip().casefold()
        return func.lower(func.trim(column)) == needle

    @staticmethod
    def _district_equals(column, value: str):
        needle = value.strip().casefold()
        return func.lower(func.trim(column)) == needle

    @staticmethod
    def _tehsil_equals_pin(column, value: str):
        needle = value.strip().casefold()
        return func.lower(func.trim(column)) == needle

    @staticmethod
    def _tehsil_equals_office(column, value: str):
        needle = value.strip().casefold()
        return func.lower(func.trim(column)) == needle

    async def _canonical_column_labels(self, column, *extra_filters) -> list[str]:
        junk = junk_labels_for_sql()
        stmt = (
            select(column, func.count().label('cnt'))
            .where(
                column.is_not(None),
                func.trim(column) != '',
                func.lower(func.trim(column)).notin_(junk),
                *extra_filters,
            )
            .group_by(column)
        )
        rows = [(row[0], int(row[1])) for row in (await self._db.execute(stmt)).all()]
        return pick_canonical_labels(rows)

    async def get(self, pincode: str) -> GeoPincode | None:
        return await self._db.get(GeoPincode, pincode)

    async def search_prefix(self, prefix: str, *, limit: int) -> list[GeoPincode]:
        stmt = (
            select(GeoPincode)
            .where(GeoPincode.pincode.startswith(prefix))
            .order_by(GeoPincode.pincode)
            .limit(limit)
        )
        return list((await self._db.execute(stmt)).scalars().all())

    async def search_place(self, term: str, *, limit: int) -> list[GeoPincode]:
        pattern = f'%{term}%'
        pin_stmt = (
            select(GeoPincode)
            .where(
                or_(
                    GeoPincode.state.ilike(pattern),
                    GeoPincode.district.ilike(pattern),
                    GeoPincode.tehsil.ilike(pattern),
                )
            )
            .order_by(GeoPincode.state, GeoPincode.district, GeoPincode.pincode)
            .limit(limit)
        )
        pins = list((await self._db.execute(pin_stmt)).scalars().all())
        if len(pins) >= limit:
            return pins
        office_stmt = (
            select(GeoPincode)
            .join(GeoOffice, GeoOffice.pincode == GeoPincode.pincode)
            .where(GeoOffice.name.ilike(pattern))
            .order_by(GeoPincode.pincode)
            .limit(limit - len(pins))
        )
        extra = list((await self._db.execute(office_stmt)).scalars().all())
        seen = {row.pincode for row in pins}
        for row in extra:
            if row.pincode not in seen:
                pins.append(row)
                seen.add(row.pincode)
        return pins

    async def list_states(self) -> list[str]:
        return await self._canonical_column_labels(GeoPincode.state)

    async def list_district_catalog(
        self,
        *,
        q: str | None = None,
        state: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[tuple[str, str]], int]:
        """Distinct (state, district) pairs for admin pickers — no pincode rows."""
        distinct = select(GeoPincode.state, GeoPincode.district).distinct()
        if state and state.strip():
            distinct = distinct.where(GeoPincode.state == state.strip())
        if q and q.strip():
            needle = re.sub(r'[%_\\]', '', q.strip())
            if needle:
                pattern = f'%{needle}%'
                distinct = distinct.where(
                    or_(
                        GeoPincode.state.ilike(pattern),
                        GeoPincode.district.ilike(pattern),
                    )
                )
        ordered = distinct.order_by(GeoPincode.state, GeoPincode.district)
        total_stmt = select(func.count()).select_from(ordered.subquery())
        total = int((await self._db.execute(total_stmt)).scalar_one())
        rows = (await self._db.execute(ordered.limit(limit).offset(offset))).all()
        return [(row.state, row.district) for row in rows], total

    async def list_districts(self, state: str) -> list[str]:
        return await self._canonical_column_labels(
            GeoPincode.district,
            self._state_equals(GeoPincode.state, state),
        )

    async def list_tehsils(self, *, state: str, district: str) -> list[str]:
        st = state.strip()
        dist = district.strip()
        junk = junk_labels_for_sql()
        # Canonical tehsil per pin (geo_pincodes), not every post-office taluk typo in geo_offices.
        from_pins = (
            select(func.trim(GeoPincode.tehsil).label('name'))
            .where(
                self._state_equals(GeoPincode.state, st),
                self._district_equals(GeoPincode.district, dist),
                GeoPincode.tehsil.is_not(None),
                GeoPincode.tehsil != '',
                func.lower(func.trim(GeoPincode.tehsil)).notin_(junk),
            )
            .distinct()
        )
        # Only when the pin row has no tehsil, fall back to office taluk for that pin.
        from_offices = (
            select(func.trim(GeoOffice.taluk).label('name'))
            .join(GeoPincode, GeoOffice.pincode == GeoPincode.pincode)
            .where(
                self._state_equals(GeoPincode.state, st),
                self._district_equals(GeoPincode.district, dist),
                or_(GeoPincode.tehsil.is_(None), func.trim(GeoPincode.tehsil) == ''),
                GeoOffice.taluk.is_not(None),
                GeoOffice.taluk != '',
                func.lower(func.trim(GeoOffice.taluk)).notin_(junk),
            )
            .distinct()
        )
        combined = union(from_pins, from_offices).subquery()
        stmt = select(combined.c.name).distinct().order_by(combined.c.name)
        seen: set[str] = set()
        out: list[str] = []
        for (raw,) in (await self._db.execute(stmt)).all():
            cleaned = normalize_area_label(raw)
            if not cleaned:
                continue
            key = cleaned.casefold()
            if key in seen:
                continue
            seen.add(key)
            out.append(cleaned)
        return out

    async def list_offices(
        self,
        *,
        state: str,
        district: str,
        tehsil: str | None,
        limit: int,
        q: str | None = None,
    ) -> list[tuple[GeoOffice, GeoPincode]]:
        filters = [
            self._state_equals(GeoPincode.state, state),
            self._district_equals(GeoPincode.district, district),
        ]
        if tehsil:
            area = tehsil.strip()
            filters.append(
                or_(
                    self._tehsil_equals_office(GeoOffice.taluk, area),
                    self._tehsil_equals_pin(GeoPincode.tehsil, area),
                )
            )
        if q:
            filters.append(GeoOffice.name.ilike(f'%{q}%'))
        stmt = (
            select(GeoOffice, GeoPincode)
            .join(GeoPincode, GeoOffice.pincode == GeoPincode.pincode)
            .where(*filters)
            .order_by(GeoOffice.name)
            .limit(limit)
        )
        return list((await self._db.execute(stmt)).all())

    async def list_pincodes(
        self, *, state: str, district: str, tehsil: str | None, limit: int
    ) -> list[GeoPincode]:
        filters = [
            self._state_equals(GeoPincode.state, state),
            self._district_equals(GeoPincode.district, district),
        ]
        if tehsil:
            area = tehsil.strip()
            office_pins = select(GeoOffice.pincode).where(self._tehsil_equals_office(GeoOffice.taluk, area))
            filters.append(
                or_(
                    self._tehsil_equals_pin(GeoPincode.tehsil, area),
                    GeoPincode.pincode.in_(office_pins),
                )
            )
        stmt = select(GeoPincode).where(*filters).order_by(GeoPincode.pincode).limit(limit)
        return list((await self._db.execute(stmt)).scalars().all())

    async def upsert_offices(self, rows: list[dict]) -> int:
        if not rows:
            return 0
        stmt = insert(GeoOffice).values(rows)
        stmt = stmt.on_conflict_do_update(
            constraint='uq_geo_offices_pincode_name',
            set_={'office_type': stmt.excluded.office_type, 'taluk': stmt.excluded.taluk},
        )
        await self._db.execute(stmt)
        await self._db.flush()
        return len(rows)

    async def upsert_rows(self, rows: list[dict[str, str | None]]) -> int:
        if not rows:
            return 0
        stmt = insert(GeoPincode).values(rows)
        stmt = stmt.on_conflict_do_update(
            index_elements=[GeoPincode.pincode],
            set_={
                'state': stmt.excluded.state,
                'district': stmt.excluded.district,
                'tehsil': stmt.excluded.tehsil,
            },
        )
        await self._db.execute(stmt)
        await self._db.flush()
        return len(rows)

    async def count(self) -> int:
        return int((await self._db.execute(select(func.count()).select_from(GeoPincode))).scalar_one())
