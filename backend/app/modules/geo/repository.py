from __future__ import annotations

import re

from sqlalchemy import Subquery, and_, func, or_, select, union
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.db.models.geo import GeoOffice, GeoPincode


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
        stmt = select(GeoPincode.state).distinct().order_by(GeoPincode.state)
        return [row[0] for row in (await self._db.execute(stmt)).all()]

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
        names = union(
            select(GeoPincode.district.label('name')).where(GeoPincode.state == st),
            select(GeoOffice.district).where(GeoOffice.state == st, GeoOffice.district.is_not(None)),
        ).subquery()
        stmt = select(names.c.name).order_by(names.c.name)
        return [row[0] for row in (await self._db.execute(stmt)).all()]

    async def list_tehsils(self, *, state: str, district: str) -> list[str]:
        st = state.strip()
        dist = district.strip()
        from_pins = (
            select(GeoPincode.tehsil.label('name'))
            .where(
                GeoPincode.state == st,
                GeoPincode.district == dist,
                GeoPincode.tehsil.is_not(None),
                GeoPincode.tehsil != '',
            )
        )
        from_offices = (
            select(GeoOffice.taluk.label('name'))
            .join(GeoPincode, GeoOffice.pincode == GeoPincode.pincode)
            .where(
                _office_in(st, dist),
                GeoOffice.taluk.is_not(None),
                GeoOffice.taluk != '',
            )
        )
        combined = union(from_pins, from_offices).subquery()
        stmt = select(combined.c.name).where(combined.c.name.is_not(None)).order_by(combined.c.name)
        return [row[0] for row in (await self._db.execute(stmt)).all() if row[0]]

    async def list_offices(
        self,
        *,
        state: str,
        district: str,
        tehsil: str | None,
        limit: int,
        q: str | None = None,
    ) -> list[tuple[GeoOffice, GeoPincode]]:
        filters = [_office_in(state.strip(), district.strip())]
        if tehsil:
            area = tehsil.strip()
            filters.append(func.coalesce(GeoOffice.taluk, GeoPincode.tehsil) == area)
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
        main = [GeoPincode.state == st, GeoPincode.district == dist]
        offices = select(GeoOffice.pincode).join(GeoPincode, GeoOffice.pincode == GeoPincode.pincode)
        offices = offices.where(_office_in(st, dist))
        if tehsil:
            area = tehsil.strip()
            main.append(GeoPincode.tehsil == area)
            offices = offices.where(GeoOffice.taluk == area)
        stmt = (
            select(GeoPincode)
            .where(or_(and_(*main), GeoPincode.pincode.in_(offices)))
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
