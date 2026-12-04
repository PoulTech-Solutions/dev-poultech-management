from __future__ import annotations

import asyncio
import calendar
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.constants import RoleName
from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError
from app.core.market_errors import MarketDataUnavailableError
from app.core.redis_conn import get_redis
from app.db.models.market import MarketRawMaterialRate
from app.db.models.users import User
from app.modules.geo.repository import GeoRepository
from app.modules.market.calendar_util import list_recent_months, week_day_span, week_of_month
from app.modules.market.necc_client import fetch_necc_sheet_html, parse_necc_html
from app.modules.market.products import MANUAL_PRODUCTS, POULTRY_PRODUCTS
from app.modules.market.raw_materials import RAW_MATERIAL_GROUPS, RAW_MATERIALS, RAW_MATERIALS_BY_CODE
from app.modules.market.repository import MarketRepository
from app.modules.market.schemas import (
    AdminDistrictHubItem,
    AdminDistrictHubListResponse,
    ManualPoultryRateReadResponse,
    ManualPoultryRateUpsertResponse,
    MarketCompareResponse,
    MarketCoverageResponse,
    MarketDashboardMetadata,
    MarketDashboardResponse,
    MarketDayPrice,
    MarketEggSheetResponse,
    MarketPoultrySheetResponse,
    MarketRateCard,
    MarketTickerItem,
    MarketTrendPoint,
    MarketTrendResponse,
    MarketZoneItem,
    MarketZonesResponse,
    RawMaterialGroupItem,
    RawMaterialRateItem,
    RawMaterialRateListResponse,
)
from app.modules.market.zones import (
    DEFAULT_FALLBACK_ZONE,
    resolve_zone_name,
    state_label_for_zone,
    validate_zone_or_raise,
)
from app.modules.users.repository import UsersRepository

log = structlog.get_logger()

_REDIS_OP_TIMEOUT = 2.0


async def _redis_get(key: str) -> str | None:
    try:
        return await asyncio.wait_for(get_redis().get(key), timeout=_REDIS_OP_TIMEOUT)
    except (TimeoutError, OSError, ConnectionError) as exc:
        log.warning('market_redis_get_skipped', key=key, error=str(exc))
        return None


async def _redis_set(key: str, value: str, *, ex: int) -> None:
    try:
        await asyncio.wait_for(get_redis().set(key, value, ex=ex), timeout=_REDIS_OP_TIMEOUT)
    except (TimeoutError, OSError, ConnectionError) as exc:
        log.warning('market_redis_set_skipped', key=key, error=str(exc))


async def _redis_incr(key: str) -> None:
    try:
        await asyncio.wait_for(get_redis().incr(key), timeout=_REDIS_OP_TIMEOUT)
    except (TimeoutError, OSError, ConnectionError) as exc:
        log.warning('market_redis_incr_skipped', key=key, error=str(exc))


async def _redis_delete(key: str) -> None:
    try:
        await asyncio.wait_for(get_redis().delete(key), timeout=_REDIS_OP_TIMEOUT)
    except (TimeoutError, OSError, ConnectionError) as exc:
        log.warning('market_redis_delete_skipped', key=key, error=str(exc))


def _money(value: Decimal) -> str:
    return f'{Decimal(value).quantize(Decimal("0.01"))}'


def _decimal_str(value: Decimal | float) -> str:
    if isinstance(value, Decimal):
        rounded = value.quantize(Decimal('0.01'))
        return str(int(rounded)) if rounded == rounded.to_integral_value() else str(rounded)
    return str(round(float(value), 2))


def _optional_price_str(value: Decimal | None) -> str:
    """Empty string when NECC has no column yet (frontend shows N/A)."""
    return _decimal_str(value) if value is not None else ''


def _today_ist() -> date:
    return datetime.now(ZoneInfo('Asia/Kolkata')).date()


def _visible_month_last_day(year: int, month: int, today: date) -> int | None:
    """Egg sheets: current month stops today. Future months are closed."""
    if month < 1 or month > 12 or year > today.year or year < today.year - 4:
        return None
    if year == today.year and month > today.month:
        return None
    if (year, month) == (today.year, today.month):
        return today.day
    return calendar.monthrange(year, month)[1]


def _poultry_horizon(today: date) -> date:
    """Culls/broilers: one extra calendar day after today (IST tomorrow)."""
    return today + timedelta(days=1)


def _visible_poultry_month_last_day(year: int, month: int, today: date) -> int | None:
    """Days through tomorrow. The slot rolls when the date, month, or year changes."""
    if month < 1 or month > 12 or year < today.year - 4:
        return None
    horizon = _poultry_horizon(today)
    if (year, month) > (horizon.year, horizon.month):
        return None
    if (year, month) == (horizon.year, horizon.month):
        return horizon.day
    return calendar.monthrange(year, month)[1]


class MarketService:
    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self._db = db
        self._settings = settings
        self._repo = MarketRepository(db)
        self._users = UsersRepository(db)

    async def _egg_calendar_triplet(
        self,
        zone_id: uuid.UUID,
        today: date,
    ) -> tuple[Decimal | None, Decimal | None, Decimal | None]:
        """IST calendar yesterday / today / tomorrow — empty when NECC has no row."""
        dates = (
            today - timedelta(days=1),
            today,
            today + timedelta(days=1),
        )
        hits = await self._repo.prices_on_dates(zone_id, list(dates))
        return hits.get(dates[0]), hits.get(dates[1]), hits.get(dates[2])

    async def _poultry_calendar_triplet(
        self,
        zone_id: uuid.UUID,
        product: str,
        today: date,
    ) -> tuple[Decimal | None, Decimal | None, Decimal | None]:
        """IST calendar yesterday / today / tomorrow — empty when staff has not published that day."""
        dates = (
            today - timedelta(days=1),
            today,
            today + timedelta(days=1),
        )
        hits = await self._repo.poultry_prices_on_dates(zone_id, product, list(dates))
        return hits.get(dates[0]), hits.get(dates[1]), hits.get(dates[2])

    async def sync_necc(self, *, year: int | None = None, month: int | None = None) -> int:
        today = _today_ist()
        year = year or today.year
        month = month or today.month
        run = await self._repo.begin_sync(year, month)
        try:
            await self._repo.lock_necc_sheet_sync(year, month)
            html = await fetch_necc_sheet_html(self._settings, year=year, month=month)
            parsed = parse_necc_html(html)
            payload = [(row.name, year, month, row.daily, row.sheet_average) for row in parsed]
            count = await self._repo.upsert_zone_rows(payload, year=year, month=month)
            await self._repo.finish_sync(run, status='ok', rows=count, error=None)
            await self._db.commit()
            await self._invalidate_dashboard_cache()
            await self._bump_egg_epoch()
            log.info('necc_sync_ok', year=year, month=month, rows=count)
            return count
        except Exception as exc:
            await self._db.rollback()
            err_run = await self._repo.begin_sync(year, month)
            await self._repo.finish_sync(err_run, status='error', rows=0, error=str(exc)[:500])
            await self._db.commit()
            log.warning('necc_sync_failed', year=year, month=month, error=str(exc))
            raise

    async def sync_recent_months(self) -> int:
        """Pull the same month/year sheets NECC exposes (ddlMonth/ddlYear), going back N months."""
        total = 0
        anchor = _today_ist()
        for year, month in list_recent_months(anchor, self._settings.market_sync_months_back):
            try:
                total += await self.sync_necc(year=year, month=month)
            except Exception:
                log.warning('necc_sync_month_failed', year=year, month=month)
        return total

    async def list_zones(self, *, include_today: bool = False) -> MarketZonesResponse:
        names = await self._repo.list_zone_names()
        today_map: dict[str, MarketTickerItem] = {}
        if include_today and names:
            try:
                snapshot = await self.compare(names)
                today_map = {item.zone: item for item in snapshot.zones}
            except MarketDataUnavailableError:
                today_map = {}
        zones = [
            MarketZoneItem(
                name=n,
                state=state_label_for_zone(n),
                today_value=today_map[n].value if n in today_map else None,
                today_change=today_map[n].change if n in today_map else None,
            )
            for n in names
        ]
        return MarketZonesResponse(
            zones=zones,
            default_zone=self._settings.market_default_zone,
        )

    async def all_cities_today(self) -> MarketCompareResponse:
        names = await self._repo.list_zone_names()
        if not names:
            raise MarketDataUnavailableError(
                'Egg rates have not been synced yet',
                details=[{'field': 'sync', 'message': 'Run NECC sync first'}],
            )
        return await self.compare(names)

    async def egg_coverage(self, zone_name: str) -> MarketCoverageResponse:
        known = set(await self._repo.list_zone_names())
        if not known:
            raise MarketDataUnavailableError('Egg rates have not been synced yet')
        zone_name = validate_zone_or_raise(zone_name, known)
        zone = await self._repo.get_zone_by_name(zone_name)
        assert zone is not None
        today = _today_ist()
        since = date(today.year - 4, 1, 1)
        grouped: dict[int, dict[int, set[int]]] = defaultdict(lambda: defaultdict(set))
        for year, month, day in await self._repo.published_dates_for_zone(zone.id, since=since):
            if date(year, month, day) > today:
                continue
            grouped[year][month].add(day)
        years = sorted(grouped, reverse=True)[:5]
        months = {str(year): sorted(grouped[year]) for year in years}
        weeks = {
            f'{year}-{month:02d}': sorted({week_of_month(day) for day in days})
            for year in years
            for month, days in grouped[year].items()
        }
        return MarketCoverageResponse(zone=zone_name, years=years, months=months, weeks=weeks)

    async def egg_trend(
        self,
        zone_name: str,
        window: str,
        *,
        year: int | None = None,
        month: int | None = None,
        week: int | None = None,
    ) -> MarketTrendResponse:
        if window not in {'days', 'month', 'year'}:
            from app.core.exceptions import AppError

            raise AppError('window must be days, month, or year', code='validation_error')
        known = set(await self._repo.list_zone_names())
        if not known:
            raise MarketDataUnavailableError('Egg rates have not been synced yet')
        zone_name = validate_zone_or_raise(zone_name, known)
        zone = await self._repo.get_zone_by_name(zone_name)
        assert zone is not None
        today = _today_ist()
        sheet_year = year or today.year
        sheet_month = month or today.month
        month_map = await self._repo.prices_for_zone_month(zone.id, sheet_year, sheet_month)
        summary = await self._repo.month_summary(zone.id, sheet_year, sheet_month)
        sheet_avg = summary.necc_sheet_average if summary else None

        points: list[MarketTrendPoint] = []
        series: list[float]
        trend_week: int | None = None
        if window == 'month':
            if not month_map:
                raise MarketDataUnavailableError(
                    f'No egg prices for {zone_name} in {sheet_year}-{sheet_month:02d}'
                )
            cutoff = _visible_month_last_day(sheet_year, sheet_month, today)
            visible_days = [d for d in sorted(month_map) if cutoff is not None and d <= cutoff]
            series = [float(month_map[d]) for d in visible_days]
            for day in visible_days:
                points.append(
                    MarketTrendPoint(
                        date=date(sheet_year, sheet_month, day).isoformat(),
                        value=float(month_map[day]),
                    )
                )
        elif window == 'year':
            year_rows = await self._repo.monthly_averages_for_year(zone.id, sheet_year)
            series = []
            for y, m, avg in year_rows:
                if date(int(y), int(m), 1) > today.replace(day=1):
                    continue
                series.append(float(avg))
                points.append(MarketTrendPoint(date=f'{y}-{m:02d}', value=float(avg)))
        else:
            if not month_map:
                raise MarketDataUnavailableError(
                    f'No egg prices for {zone_name} in {sheet_year}-{sheet_month:02d}'
                )
            if week is not None:
                from app.core.exceptions import AppError

                try:
                    start, end = week_day_span(sheet_year, sheet_month, week)
                except ValueError as exc:
                    raise AppError(str(exc), code='validation_error') from exc
                trend_week = week
            else:
                start, end = 1, 31
            cutoff = _visible_month_last_day(sheet_year, sheet_month, today) or 0
            end = min(end, cutoff)
            days = [d for d in sorted(month_map) if start <= d <= end]
            if week is None:
                days = days[-7:]
            series = []
            for day in days:
                val = float(month_map[day])
                series.append(val)
                points.append(
                    MarketTrendPoint(
                        date=date(sheet_year, sheet_month, day).isoformat(),
                        value=val,
                    )
                )
        if not series:
            raise MarketDataUnavailableError('No trend data for this window')
        return MarketTrendResponse(
            zone=zone_name,
            window=window,
            series=series,
            points=points,
            year=sheet_year,
            month=sheet_month if window in {'days', 'month'} else None,
            week=trend_week,
            sheet_average=_decimal_str(sheet_avg) if sheet_avg is not None else None,
        )

    async def egg_sheet(self, zone_name: str, year: int, month: int) -> MarketEggSheetResponse:
        known = set(await self._repo.list_zone_names())
        zone_name = validate_zone_or_raise(zone_name, known)
        zone = await self._repo.get_zone_by_name(zone_name)
        assert zone is not None
        month_map = await self._repo.prices_for_zone_month(zone.id, year, month)
        if not month_map:
            raise MarketDataUnavailableError(f'No synced NECC sheet for {zone_name} {year}-{month:02d}')
        summary = await self._repo.month_summary(zone.id, year, month)
        today = _today_ist()
        cutoff = _visible_month_last_day(year, month, today)
        days: list[MarketDayPrice] = []
        for day in sorted(month_map):
            if cutoff is None or day > cutoff:
                continue
            days.append(
                MarketDayPrice(
                    day=day,
                    date=date(year, month, day).isoformat(),
                    price=_decimal_str(month_map[day]),
                )
            )
        if not days:
            raise MarketDataUnavailableError(f'No synced NECC sheet for {zone_name} {year}-{month:02d}')
        prev_p, today_p, next_p = await self._egg_calendar_triplet(zone.id, today)
        yday = _decimal_str(prev_p) if prev_p is not None else None
        tday = _decimal_str(today_p) if today_p is not None else None
        tmrw = _decimal_str(next_p) if next_p is not None else None
        return MarketEggSheetResponse(
            zone=zone_name,
            year=year,
            month=month,
            today=tday,
            yesterday=yday,
            tomorrow=tmrw,
            necc_sheet_average=_decimal_str(summary.necc_sheet_average)
            if summary and summary.necc_sheet_average is not None
            else None,
            computed_daily_average=_decimal_str(summary.computed_daily_average)
            if summary and summary.computed_daily_average is not None
            else None,
            days=days,
        )

    async def poultry_coverage(self, product: str, zone_name: str) -> MarketCoverageResponse:
        self._assert_poultry_product(product)
        known = set(await self._repo.list_zone_names())
        if not known:
            raise MarketDataUnavailableError('No NECC zones in database')
        zone_name = validate_zone_or_raise(zone_name, known)
        zone = await self._repo.get_zone_by_name(zone_name)
        assert zone is not None
        today = _today_ist()
        horizon = _poultry_horizon(today)
        # Through tomorrow. Next month/year opens only when tomorrow falls there.
        years = list(range(horizon.year, today.year - 5, -1))
        months: dict[str, list[int]] = {}
        weeks: dict[str, list[int]] = {}
        for year in years:
            last_month = horizon.month if year == horizon.year else 12
            months[str(year)] = list(range(1, last_month + 1))
            for month in range(1, last_month + 1):
                last = _visible_poultry_month_last_day(year, month, today)
                assert last is not None
                weeks[f'{year}-{month:02d}'] = list(range(1, week_of_month(last) + 1))
        return MarketCoverageResponse(zone=zone_name, years=years, months=months, weeks=weeks)

    async def poultry_trend(
        self,
        product: str,
        zone_name: str,
        window: str,
        *,
        year: int | None = None,
        month: int | None = None,
        week: int | None = None,
    ) -> MarketTrendResponse:
        self._assert_poultry_product(product)
        if window not in {'days', 'month', 'year'}:
            from app.core.exceptions import AppError

            raise AppError('window must be days, month, or year', code='validation_error')
        known = set(await self._repo.list_zone_names())
        if not known:
            raise MarketDataUnavailableError('No NECC zones in database')
        zone_name = validate_zone_or_raise(zone_name, known)
        zone = await self._repo.get_zone_by_name(zone_name)
        assert zone is not None
        today = _today_ist()
        sheet_year = year or today.year
        sheet_month = month or today.month
        if window == 'year':
            if sheet_year > today.year or sheet_year < today.year - 4:
                raise MarketDataUnavailableError(
                    f'No {product} rates for {zone_name} {sheet_year}'
                )
            last_day = None
        else:
            last_day = _visible_poultry_month_last_day(sheet_year, sheet_month, today)
            if last_day is None:
                raise MarketDataUnavailableError(
                    f'No {product} rates for {zone_name} {sheet_year}-{sheet_month:02d}'
                )
        month_map = await self._repo.poultry_prices_for_month(zone.id, product, sheet_year, sheet_month)
        unit = POULTRY_PRODUCTS[product]['unit']

        points: list[MarketTrendPoint] = []
        series: list[float] = []
        trend_week: int | None = None
        if window == 'month':
            # Saved days through tomorrow. Days with no rate stay off the line.
            assert last_day is not None
            for day in sorted(month_map):
                if day > last_day:
                    continue
                val = float(month_map[day])
                series.append(val)
                points.append(
                    MarketTrendPoint(
                        date=date(sheet_year, sheet_month, day).isoformat(),
                        value=val,
                    )
                )
        elif window == 'year':
            year_rows = await self._repo.poultry_monthly_averages_for_year(
                zone.id, product, sheet_year
            )
            # A month with no saved rows is omitted. Months after tomorrow are omitted.
            horizon_month = _poultry_horizon(today).replace(day=1)
            for y, m, avg in year_rows:
                if date(int(y), int(m), 1) > horizon_month:
                    continue
                series.append(float(avg))
                points.append(MarketTrendPoint(date=f'{y}-{m:02d}', value=float(avg)))
        else:
            assert last_day is not None
            if week is not None:
                from app.core.exceptions import AppError

                try:
                    start, end = week_day_span(sheet_year, sheet_month, week)
                except ValueError as exc:
                    raise AppError(str(exc), code='validation_error') from exc
                end = min(end, last_day)
                if start > last_day:
                    raise MarketDataUnavailableError(
                        f'No {product} rates for {zone_name} {sheet_year}-{sheet_month:02d}'
                    )
                trend_week = week
            else:
                end = last_day
                start = max(1, end - 6)
            for day in range(start, end + 1):
                if day not in month_map:
                    continue
                val = float(month_map[day])
                series.append(val)
                points.append(
                    MarketTrendPoint(
                        date=date(sheet_year, sheet_month, day).isoformat(),
                        value=val,
                    )
                )
        return MarketTrendResponse(
            zone=zone_name,
            window=window,
            unit=unit,
            series=series,
            points=points,
            year=sheet_year,
            month=sheet_month if window in {'days', 'month'} else None,
            week=trend_week,
            sheet_average=None,
        )

    async def poultry_sheet(
        self, product: str, zone_name: str, year: int, month: int
    ) -> MarketPoultrySheetResponse:
        self._assert_poultry_product(product)
        known = set(await self._repo.list_zone_names())
        zone_name = validate_zone_or_raise(zone_name, known)
        zone = await self._repo.get_zone_by_name(zone_name)
        assert zone is not None
        month_map = await self._repo.poultry_prices_for_month(zone.id, product, year, month)
        today = _today_ist()
        last_day = _visible_poultry_month_last_day(year, month, today)
        if last_day is None:
            raise MarketDataUnavailableError(
                f'No {product} rates for {zone_name} {year}-{month:02d}'
            )
        days: list[MarketDayPrice] = []
        visible_prices: list[Decimal] = []
        for day in range(1, last_day + 1):
            price = month_map.get(day)
            if price is not None:
                visible_prices.append(price)
            days.append(
                MarketDayPrice(
                    day=day,
                    date=date(year, month, day).isoformat(),
                    price=_decimal_str(price) if price is not None else None,
                )
            )
        month_avg = (
            sum(visible_prices, Decimal(0)) / Decimal(len(visible_prices)) if visible_prices else None
        )
        prev_p, today_p, next_p = await self._poultry_calendar_triplet(zone.id, product, today)
        yday = _decimal_str(prev_p) if prev_p is not None else None
        tday = _decimal_str(today_p) if today_p is not None else None
        tmrw = _decimal_str(next_p) if next_p is not None else None
        return MarketPoultrySheetResponse(
            product=product,
            zone=zone_name,
            year=year,
            month=month,
            today=tday,
            yesterday=yday,
            tomorrow=tmrw,
            month_average=_decimal_str(month_avg) if month_avg is not None else None,
            days=days,
        )

    @staticmethod
    def _assert_poultry_product(product: str) -> None:
        if product not in MANUAL_PRODUCTS:
            from app.core.exceptions import AppError

            raise AppError('product must be culls or broilers', code='validation_error')

    async def set_preferred_zone(
        self,
        user_id: uuid.UUID,
        zone: str,
        *,
        session_id: uuid.UUID | None = None,
    ) -> str:
        known = set(await self._repo.list_zone_names())
        validate_zone_or_raise(zone, known)
        user = await self._users.get_self(user_id)
        if user is None or user.profile is None:
            raise MarketDataUnavailableError('Profile required to save zone preference')
        user.profile.market_preferred_zone = zone
        await self._db.commit()
        await self._invalidate_dashboard_cache(user_id=user_id)
        if session_id is not None:
            from app.core.store import warm_session_caches
            from app.core.user_snapshot import permission_codes, profile_snapshot

            fresh = await self._users.get_self(user_id)
            assert fresh is not None
            pwd = fresh.password_changed_at
            if pwd is not None and pwd.tzinfo is None:
                pwd = pwd.replace(tzinfo=UTC)
            epoch = '' if pwd is None else str(int(pwd.timestamp()))
            await warm_session_caches(
                session_id=str(session_id),
                user_id=str(fresh.id),
                role=fresh.role.name,
                is_active=fresh.is_active,
                is_email_verified=fresh.is_email_verified,
                permissions=permission_codes(fresh),
                pwd_epoch=epoch,
                token_version=fresh.token_version,
                profile=profile_snapshot(fresh),
            )
        return zone

    async def upsert_manual_poultry_rates(
        self,
        *,
        product: str,
        zone_name: str,
        today: Decimal | None,
        yesterday: Decimal | None,
        tomorrow: Decimal | None,
        updated_by: uuid.UUID,
        actor_role: str,
        apply_all_zones: bool = False,
    ) -> ManualPoultryRateUpsertResponse:
        known = set(await self._repo.list_zone_names())
        if not known:
            raise MarketDataUnavailableError('No NECC zones in database')
        zone_name = validate_zone_or_raise(zone_name.strip(), known)
        today_d = _today_ist()
        writes: list[tuple[date, Decimal]] = []
        if today is not None:
            writes.append((today_d, today))
        if yesterday is not None:
            writes.append((today_d - timedelta(days=1), yesterday))
        if tomorrow is not None:
            writes.append((today_d + timedelta(days=1), tomorrow))

        target_names = sorted(known) if apply_all_zones else [zone_name]
        for name in target_names:
            zone = await self._repo.get_zone_by_name(name)
            assert zone is not None
            await self._repo.lock_poultry_channel(zone.id, product)
            for rate_date, price in writes:
                await self._assert_poultry_writable(
                    zone_id=zone.id,
                    product=product,
                    rate_date=rate_date,
                    today_d=today_d,
                    actor_role=actor_role,
                )
                await self._repo.upsert_poultry_daily(
                    zone_id=zone.id,
                    product=product,
                    rate_date=rate_date,
                    price=price,
                    source='manual',
                    updated_by=updated_by,
                )
        try:
            await self._db.commit()
        except IntegrityError:
            await self._db.rollback()
            raise ConflictError(
                'A rate for this city, product, and day already exists',
                code='rate_conflict',
            ) from None
        await self._bump_rates_epoch()
        await self._invalidate_dashboard_cache()
        log.info(
            'poultry_rates_upsert_ok',
            product=product,
            zone=zone_name,
            zones_updated=len(target_names),
            apply_all=apply_all_zones,
        )
        read = await self.read_manual_poultry_rates(
            product=product, zone_name=zone_name, actor_role=actor_role
        )
        return ManualPoultryRateUpsertResponse(
            product=read.product,
            zone=read.zone,
            source=read.source,
            today=read.today or (_decimal_str(today) if today is not None else ''),
            yesterday=read.yesterday,
            tomorrow=read.tomorrow,
            today_source_date=read.today_source_date,
            yesterday_source_date=read.yesterday_source_date,
            today_carried=read.today_carried,
            yesterday_carried=read.yesterday_carried,
            today_editable=read.today_editable,
            yesterday_editable=read.yesterday_editable,
            tomorrow_editable=read.tomorrow_editable,
            zones_updated=len(target_names),
            apply_all_zones=apply_all_zones,
        )

    async def _assert_poultry_writable(
        self,
        *,
        zone_id: uuid.UUID,
        product: str,
        rate_date: date,
        today_d: date,
        actor_role: str,
    ) -> None:
        if actor_role in {RoleName.ADMIN, RoleName.SUPER_ADMIN}:
            return
        if rate_date > today_d:
            return
        existing = await self._repo.poultry_price_on_date(zone_id, product, rate_date)
        if existing is not None:
            raise ForbiddenError(
                'Staff cannot change yesterday or today once that day has a rate. Ask an admin.',
                code='rate_locked',
            )

    async def list_admin_district_hubs(
        self,
        *,
        q: str | None = None,
        state: str | None = None,
        hub: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> AdminDistrictHubListResponse:
        """Staff picker: geo district + state mapped to one NECC hub (rates still per hub)."""
        cap = min(max(limit, 1), 50)
        off = max(offset, 0)
        geo = GeoRepository(self._db)
        known = set(await self._repo.list_zone_names())
        fallback = self._settings.market_default_zone or DEFAULT_FALLBACK_ZONE

        def _row_item(st: str, dist: str) -> AdminDistrictHubItem:
            zone, _, status = resolve_zone_name(
                preferred=None,
                village_city=None,
                district=dist,
                state=st,
                tehsil=None,
                pincode=None,
                known_zones=known,
                fallback=fallback,
            )
            return AdminDistrictHubItem(state=st, district=dist, hub=zone, match_status=status)

        items: list[AdminDistrictHubItem] = []
        hub_filter = (hub or '').strip() or None
        if hub_filter:
            _, catalog_total = await geo.list_district_catalog(q=q, state=state, limit=1, offset=0)
            batch = 100
            cursor = 0
            while len(items) < cap and cursor < catalog_total:
                rows, _ = await geo.list_district_catalog(
                    q=q, state=state, limit=batch, offset=cursor
                )
                if not rows:
                    break
                for st, dist in rows:
                    item = _row_item(st, dist)
                    if item.hub == hub_filter:
                        items.append(item)
                        if len(items) >= cap:
                            break
                cursor += batch
            return AdminDistrictHubListResponse(
                items=items,
                total=len(items),
                limit=cap,
                offset=0,
                has_more=False,
            )

        rows, total = await geo.list_district_catalog(q=q, state=state, limit=cap, offset=off)
        items = [_row_item(st, dist) for st, dist in rows]
        return AdminDistrictHubListResponse(
            items=items,
            total=total,
            limit=cap,
            offset=off,
            has_more=off + len(items) < total,
        )

    async def read_manual_poultry_rates(
        self, *, product: str, zone_name: str, actor_role: str = 'staff'
    ) -> ManualPoultryRateReadResponse:
        known = set(await self._repo.list_zone_names())
        if not known:
            raise MarketDataUnavailableError('No NECC zones in database')
        zone_name = validate_zone_or_raise(zone_name.strip(), known)
        zone = await self._repo.get_zone_by_name(zone_name)
        assert zone is not None
        today_d = _today_ist()
        yday = today_d - timedelta(days=1)
        # Exact calendar dates only: a day nobody entered stays empty (UI shows N/A).
        today_p = await self._repo.poultry_price_on_date(zone.id, product, today_d)
        y_p = await self._repo.poultry_price_on_date(zone.id, product, yday)
        next_p = await self._repo.poultry_price_on_date(zone.id, product, today_d + timedelta(days=1))
        today_exact = today_p is not None
        y_exact = y_p is not None
        can_override = actor_role in {RoleName.ADMIN, RoleName.SUPER_ADMIN}
        return ManualPoultryRateReadResponse(
            product=product,
            zone=zone_name,
            source='manual',
            today=_decimal_str(today_p) if today_p is not None else None,
            yesterday=_decimal_str(y_p) if y_p is not None else None,
            tomorrow=_decimal_str(next_p) if next_p is not None else None,
            today_source_date=today_d.isoformat() if today_exact else None,
            yesterday_source_date=yday.isoformat() if y_exact else None,
            today_carried=False,
            yesterday_carried=False,
            today_editable=can_override or not today_exact,
            yesterday_editable=can_override or not y_exact,
            tomorrow_editable=True,
        )

    async def dashboard(
        self,
        user: User,
        *,
        zone_query: str | None = None,
    ) -> MarketDashboardResponse:
        cache_key = await self._dashboard_cache_key(user.id, zone_query, user.profile)
        if self._settings.market_dashboard_cache_seconds > 0:
            cached = await _redis_get(cache_key)
            if cached:
                return MarketDashboardResponse.model_validate_json(cached)

        names = await self._repo.list_zone_names()
        if not names:
            raise MarketDataUnavailableError(
                'Egg rates have not been synced yet',
                details=[{'field': 'sync', 'message': 'No NECC data in database'}],
            )
        known = set(names)
        profile = user.profile
        if zone_query is not None:
            selected = validate_zone_or_raise(zone_query.strip(), known)
            resolved = None
            match_status = 'explicit'
        else:
            preferred = profile.market_preferred_zone if profile else None
            selected, resolved, match_status = resolve_zone_name(
                preferred=preferred,
                village_city=profile.village_city if profile else None,
                tehsil=profile.tehsil if profile else None,
                district=profile.district if profile else None,
                state=profile.state if profile else None,
                pincode=profile.pincode if profile else None,
                known_zones=known,
                fallback=self._settings.market_default_zone or DEFAULT_FALLBACK_ZONE,
            )
            selected = validate_zone_or_raise(selected, known)

        zone = await self._repo.get_zone_by_name(selected)
        assert zone is not None
        today = _today_ist()
        month_map = await self._repo.prices_for_zone_month(zone.id, today.year, today.month)
        if not month_map:
            raise MarketDataUnavailableError(
                f'No egg prices for {selected} this month',
                details=[{'field': 'zone', 'message': selected}],
            )

        prev_p, today_p, next_p = await self._egg_calendar_triplet(zone.id, today)
        is_live_today = today_p is not None
        price_as_of = today.isoformat() if is_live_today else None

        month_series = [float(month_map[d]) for d in sorted(month_map)]
        year_rows = await self._repo.monthly_averages(zone.id, months=12)
        year_series = [float(avg) for _, _, avg in year_rows] or month_series[-12:]
        history_days = 7
        history: list[float] = []
        for offset in range(history_days - 1, -1, -1):
            d = today - timedelta(days=offset)
            p = await self._repo.price_on_date(zone.id, d)
            if p is not None:
                history.append(float(p))

        change = (
            float(today_p - prev_p) if today_p is not None and prev_p is not None else 0.0
        )
        sync = await self._repo.latest_successful_sync()
        fetched_at = sync.finished_at.isoformat() if sync and sync.finished_at else None
        summary = await self._repo.month_summary(zone.id, today.year, today.month)
        necc_avg = summary.necc_sheet_average if summary else None
        comp_avg = summary.computed_daily_average if summary else None

        rate = MarketRateCard(
            id='eggs',
            title='Eggs',
            unit='per 100 eggs (NECC suggested)',
            source='necc',
            live=True,
            value=_optional_price_str(today_p),
            previousValue=_optional_price_str(prev_p),
            nextValue=_optional_price_str(next_p),
            month=month_series,
            year=year_series,
            history=history or month_series[-7:],
            zone=selected,
            month_average=_decimal_str(comp_avg) if comp_avg is not None else None,
            necc_sheet_average=_decimal_str(necc_avg) if necc_avg is not None else None,
        )
        poultry_cards: list[MarketRateCard] = []
        ticker = [
            MarketTickerItem(
                label='Egg rate',
                value=rate.value,
                change=round(change, 2),
                zone=selected,
            )
        ]
        for product in sorted(MANUAL_PRODUCTS):
            card = await self._poultry_rate_card(zone.id, product, selected, today)
            if card is None:
                continue
            poultry_cards.append(card)
            if not card.value:
                continue
            today_for_change = Decimal(card.value)
            prev_for_change = (
                Decimal(card.previousValue) if card.previousValue else today_for_change
            )
            ticker.append(
                MarketTickerItem(
                    label=POULTRY_PRODUCTS[product]['ticker_label'],
                    value=card.value,
                    change=round(float(today_for_change - prev_for_change), 2),
                    zone=selected,
                )
            )
        rates = [rate, *poultry_cards]
        meta = MarketDashboardMetadata(
            selected_zone=selected,
            resolved_zone=resolved,
            match_status=match_status,
            fallback_zone=self._settings.market_default_zone,
            fetched_at=fetched_at,
            zones_version=fetched_at,
            price_as_of=price_as_of,
            is_live_today=is_live_today,
        )
        body = MarketDashboardResponse(metadata=meta, rates=rates, ticker=ticker)
        if self._settings.market_dashboard_cache_seconds > 0:
            await _redis_set(
                cache_key,
                body.model_dump_json(),
                ex=self._settings.market_dashboard_cache_seconds,
            )
        return body

    async def compare(self, zones: list[str]) -> MarketCompareResponse:
        known = set(await self._repo.list_zone_names())
        if not known:
            raise MarketDataUnavailableError('No synced NECC data')
        items: list[MarketTickerItem] = []
        today = _today_ist()
        sync = await self._repo.latest_successful_sync()
        limit = self._settings.market_compare_max_zones
        for name in zones[:limit]:
            name = validate_zone_or_raise(name.strip(), known)
            zone = await self._repo.get_zone_by_name(name)
            assert zone
            month_map = await self._repo.prices_for_zone_month(zone.id, today.year, today.month)
            if not month_map:
                continue
            prev_p, today_p, _ = await self._egg_calendar_triplet(zone.id, today)
            if today_p is None:
                continue
            change = float(today_p - prev_p) if prev_p is not None else 0.0
            items.append(
                MarketTickerItem(
                    label='Egg rate',
                    value=_decimal_str(today_p),
                    change=round(change, 2),
                    zone=name,
                )
            )
        if not items:
            raise MarketDataUnavailableError('No prices for requested zones')
        as_of = sync.finished_at.isoformat() if sync and sync.finished_at else None
        return MarketCompareResponse(zones=items, as_of=as_of)

    def _cache_key(
        self,
        user_id: uuid.UUID,
        zone_query: str | None,
        profile: object | None = None,
    ) -> str:
        suffix = zone_query or 'profile'
        pin = getattr(profile, 'pincode', None) or ''
        district = getattr(profile, 'district', None) or ''
        preferred = getattr(profile, 'market_preferred_zone', None) or ''
        return f'market:dash:{user_id}:{suffix}:{pin}:{district}:{preferred}'

    async def _dashboard_cache_key(
        self,
        user_id: uuid.UUID,
        zone_query: str | None,
        profile: object | None = None,
    ) -> str:
        epoch = await self._rates_epoch()
        return f'{self._cache_key(user_id, zone_query, profile)}:p{epoch}:{_today_ist().isoformat()}'

    async def _rates_epoch(self) -> int:
        egg = await _redis_get('market:egg:epoch')
        poultry = await _redis_get('market:poultry:epoch')
        return max(int(egg) if egg else 0, int(poultry) if poultry else 0)

    async def _bump_egg_epoch(self) -> None:
        await _redis_incr('market:egg:epoch')

    async def _bump_rates_epoch(self) -> None:
        await _redis_incr('market:poultry:epoch')

    async def _poultry_rate_card(
        self,
        zone_id: uuid.UUID,
        product: str,
        zone_name: str,
        today: date,
    ) -> MarketRateCard | None:
        meta = POULTRY_PRODUCTS[product]
        # Always return the card. Missing yesterday/today/tomorrow stay empty (UI shows N/A).
        # Do not hide the product when this zone has no manual rows yet.
        since = today - timedelta(days=370)
        daily_rows = await self._repo.poultry_prices_since(zone_id, product, since)
        history_dates = [today - timedelta(days=offset) for offset in range(6, -1, -1)]
        triplet_dates = (today - timedelta(days=1), today, today + timedelta(days=1))
        lookup_dates = list(dict.fromkeys([*history_dates, *triplet_dates]))
        hits = await self._repo.poultry_prices_on_dates(zone_id, product, lookup_dates)
        prev_p, today_p, next_p = (
            hits.get(triplet_dates[0]),
            hits.get(triplet_dates[1]),
            hits.get(triplet_dates[2]),
        )
        month_map = await self._repo.poultry_prices_for_month(zone_id, product, today.year, today.month)
        month_series = [float(month_map[d]) for d in sorted(month_map)] if month_map else []
        # Real entries only: months/days nobody entered are left out, never filled.
        year_series = _poultry_month_averages(daily_rows, today)
        history = [float(hits[d]) for d in history_dates if d in hits]

        return MarketRateCard(
            id=meta['id'],
            title=meta['title'],
            unit=meta['unit'],
            source='manual',
            live=True,
            value=_optional_price_str(today_p),
            previousValue=_optional_price_str(prev_p),
            nextValue=_optional_price_str(next_p),
            month=month_series,
            year=year_series,
            history=history,
            zone=zone_name,
        )

    async def list_raw_material_rates(self) -> RawMaterialRateListResponse:
        stored = {row.code: row for row in await self._repo.list_raw_material_rates()}
        items = [self._raw_material_item(spec.code, stored.get(spec.code)) for spec in RAW_MATERIALS]
        groups = [RawMaterialGroupItem(id=group_id, title=title) for group_id, title in RAW_MATERIAL_GROUPS]
        return RawMaterialRateListResponse(groups=groups, items=items)

    async def upsert_raw_material_rate(
        self,
        code: str,
        price: Decimal,
        updated_by: uuid.UUID,
    ) -> RawMaterialRateItem:
        spec = RAW_MATERIALS_BY_CODE.get(code)
        if spec is None:
            raise NotFoundError('Unknown raw material', code='raw_material_not_found')
        await self._repo.upsert_raw_material_rate(code=code, price=price, updated_by=updated_by)
        await self._db.commit()
        row = await self._repo.get_raw_material_rate(code)
        log.info('raw_material_rate_upsert_ok', code=code, price=_money(price))
        return self._raw_material_item(code, row)

    def _raw_material_item(self, code: str, row: MarketRawMaterialRate | None) -> RawMaterialRateItem:
        spec = RAW_MATERIALS_BY_CODE[code]
        price = row.price if row is not None else spec.default_price
        return RawMaterialRateItem(
            id=spec.code,
            name=spec.name,
            group=spec.group,
            price=_money(price),
            updated_at=row.updated_at if row is not None else None,
        )

    async def _invalidate_dashboard_cache(self, user_id: uuid.UUID | None = None) -> None:
        if user_id:
            await _redis_delete(await self._dashboard_cache_key(user_id, None))
            return
        try:
            redis = get_redis()
            async for key in redis.scan_iter(match='market:dash:*', count=100):
                await asyncio.wait_for(redis.delete(key), timeout=_REDIS_OP_TIMEOUT)
        except (TimeoutError, OSError, ConnectionError) as exc:
            log.warning('market_redis_scan_delete_skipped', error=str(exc))


def _poultry_month_averages(rows: list[tuple[date, Decimal]], anchor: date, count: int = 12) -> list[float]:
    buckets: dict[tuple[int, int], list[Decimal]] = defaultdict(list)
    for d, price in rows:
        buckets[(d.year, d.month)].append(price)
    series: list[float] = []
    for year, month in reversed(list_recent_months(anchor, count)):
        vals = buckets.get((year, month))
        if vals:
            series.append(float(sum(vals) / len(vals)))
    return series
