from __future__ import annotations

import re

from sqlalchemy import Subquery, and_, func, or_, select, union
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.db.models.geo import GeoOffice, GeoPincode
from app.modules.geo.names import junk_labels_for_sql, normalize_area_label, pick_canonical_labels


def _office_in(state: str, district: str) -> ColumnElement[bool]:
    """By the office's own place; rows without one use their pincode's."""
    return or_(
        and_(GeoOffice.state == state, GeoOffice.district == district),
        and_(GeoOffice.district.is_(None), GeoPincode.state == state, GeoPincode.district == district),
    )


def _districts() -> Subquery:
    """Distinct (state, district), including districts that are no pincode's main one."""
    return union(
        select(GeoPincode.state.label('state'), GeoPincode.district.label('district')),
        select(GeoOffice.state, GeoOffice.district).where(GeoOffice.district.is_not(None)),
    ).subquery()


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
        places = _districts()
        distinct = select(places.c.state, places.c.district)
        if state and state.strip():
            distinct = distinct.where(places.c.state == state.strip())
        if q and q.strip():
            needle = re.sub(r'[%_\\]', '', q.strip())
            if needle:
                pattern = f'%{needle}%'
                distinct = distinct.where(
                    or_(
                        places.c.state.ilike(pattern),
                        places.c.district.ilike(pattern),
                    )
                )
        ordered = distinct.order_by(places.c.state, places.c.district)
        total_stmt = select(func.count()).select_from(ordered.subquery())
        total = int((await self._db.execute(total_stmt)).scalar_one())
        rows = (await self._db.execute(ordered.limit(limit).offset(offset))).all()
        return [(row.state, row.district) for row in rows], total

    async def list_districts(self, state: str) -> list[str]:
        st = state.strip()
        pin_districts = await self._canonical_column_labels(
            GeoPincode.district,
            self._state_equals(GeoPincode.state, st),
        )
        office_districts = await self._canonical_column_labels(
            GeoOffice.district,
            self._state_equals(GeoOffice.state, st),
            GeoOffice.district.is_not(None),
        )
        seen = {name.casefold(): name for name in pin_districts}
        for name in office_districts:
            key = name.casefold()
            if key not in seen:
                seen[key] = name
        return sorted(seen.values(), key=str.casefold)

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
                _office_in(st, dist),
                or_(
                    GeoPincode.tehsil.is_(None),
                    func.trim(GeoPincode.tehsil) == '',
                    and_(
                        GeoOffice.district.is_not(None),
                        self._district_equals(GeoOffice.district, dist),
                    ),
                ),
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
        st, dist = state.strip(), district.strip()
        filters = [_office_in(st, dist)]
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
        st, dist = state.strip(), district.strip()
        main_filters = [
            self._state_equals(GeoPincode.state, st),
            self._district_equals(GeoPincode.district, dist),
        ]
        offices = select(GeoOffice.pincode).join(
            GeoPincode, GeoOffice.pincode == GeoPincode.pincode
        )
        offices = offices.where(_office_in(st, dist))
        if tehsil:
            area = tehsil.strip()
            main_filters.append(self._tehsil_equals_pin(GeoPincode.tehsil, area))
            offices = offices.where(self._tehsil_equals_office(GeoOffice.taluk, area))
        stmt = (
            select(GeoPincode)
            .where(or_(and_(*main_filters), GeoPincode.pincode.in_(offices)))
            .order_by(GeoPincode.pincode)
            .limit(limit)
        )
        return list((await self._db.execute(stmt)).scalars().all())

    async def place_has_pincode(
        self, pincode: str, *, state: str, district: str, tehsil: str | None
    ) -> bool:
        """True when some office of this pincode is in the given district (and taluka)."""
        stmt = select(GeoOffice.id).where(
            GeoOffice.pincode == pincode,
            GeoOffice.state == state,
            GeoOffice.district == district,
        )
        if tehsil:
            stmt = stmt.where(GeoOffice.taluk == tehsil)
        return (await self._db.execute(stmt.limit(1))).first() is not None

    async def count(self) -> int:
        return int((await self._db.execute(select(func.count()).select_from(GeoPincode))).scalar_one())
