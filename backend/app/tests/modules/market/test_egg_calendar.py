from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.market import MarketEggDaily, MarketEggZone, MarketSyncRun
from app.tests.conftest import bearer, login, register_and_verify, tokens_email

pytestmark = pytest.mark.asyncio


async def _seed_ajmer_gap(db: AsyncSession, today: date) -> None:
    """Ajmer with prices only on today-2 (NECC-style gap for yesterday/today/tomorrow)."""
    zone = MarketEggZone(necc_name='Ajmer', lookup_key='ajmer')
    db.add(zone)
    await db.flush()
    anchor = today - timedelta(days=2)
    if anchor.month != today.month or today.day < 3:
        pytest.skip('fixture needs anchor day in same month')
    db.add(
        MarketEggDaily(
            zone_id=zone.id,
            rate_date=anchor,
            price=Decimal('585'),
            sheet_year=today.year,
            sheet_month=today.month,
        )
    )
    db.add(
        MarketSyncRun(
            sheet_year=today.year,
            sheet_month=today.month,
            status='ok',
            rows_upserted=1,
            started_at=datetime.now(UTC),
            finished_at=datetime.now(UTC),
        )
    )
    await db.commit()


async def test_dashboard_respects_explicit_zone_query(
    client: AsyncClient, seeded, db: AsyncSession
) -> None:
    await register_and_verify(client)
    tokens = await login(client, tokens_email(client))
    today = datetime.now(ZoneInfo('Asia/Kolkata')).date()
    await _seed_ajmer_gap(db, today=today)
    response = await client.get(
        '/api/v1/market/dashboard',
        params={'zone': 'Ajmer'},
        headers=bearer(tokens),
    )
    assert response.status_code == 200, response.text
    eggs = response.json()['rates'][0]
    assert eggs['id'] == 'eggs'
    assert response.json()['metadata']['selected_zone'] == 'Ajmer'
    assert eggs['value'] == ''
    assert eggs['previousValue'] == ''
    assert eggs['nextValue'] == ''


async def test_egg_sheet_calendar_triplet_strict(
    client: AsyncClient, seeded, db: AsyncSession
) -> None:
    await register_and_verify(client)
    tokens = await login(client, tokens_email(client))
    today = datetime.now(ZoneInfo('Asia/Kolkata')).date()
    await _seed_ajmer_gap(db, today=today)
    response = await client.get(
        '/api/v1/market/eggs/sheet',
        params={'zone': 'Ajmer', 'year': today.year, 'month': today.month},
        headers=bearer(tokens),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['today'] is None
    assert body['yesterday'] is None
    assert body['tomorrow'] is None
    assert len(body['days']) == 1


async def test_egg_sheet_yesterday_when_today_missing(client: AsyncClient, seeded, db: AsyncSession) -> None:
    await register_and_verify(client)
    tokens = await login(client, tokens_email(client))
    today = datetime.now(ZoneInfo('Asia/Kolkata')).date()
    zone = MarketEggZone(necc_name='Patna', lookup_key='patna')
    db.add(zone)
    await db.flush()
    yday = today - timedelta(days=1)
    db.add(
        MarketEggDaily(
            zone_id=zone.id,
            rate_date=yday,
            price=Decimal('645'),
            sheet_year=today.year,
            sheet_month=today.month,
        )
    )
    await db.commit()
    response = await client.get(
        '/api/v1/market/eggs/sheet',
        params={'zone': 'Patna', 'year': today.year, 'month': today.month},
        headers=bearer(tokens),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['yesterday'] == '645'
    assert body['today'] is None
    assert body['tomorrow'] is None


async def test_unknown_zone_returns_404(client: AsyncClient, seeded) -> None:
    await register_and_verify(client)
    tokens = await login(client, tokens_email(client))
    response = await client.get(
        '/api/v1/market/eggs/sheet',
        params={'zone': "'; DROP TABLE market_egg_zones; --", 'year': 2026, 'month': 11},
        headers=bearer(tokens),
    )
    assert response.status_code == 404
    assert response.json()['error']['code'] == 'market_zone_not_found'
