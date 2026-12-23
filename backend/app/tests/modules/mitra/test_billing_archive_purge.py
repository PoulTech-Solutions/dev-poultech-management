from __future__ import annotations

from httpx import AsyncClient
from sqlalchemy import func, select

from app.db.models.audit import AuditLog
from app.tests.conftest import bearer, register_and_verify
from app.tests.modules.mitra.payloads import LAYER_UNIT_CREATE

_UNIT = {**LAYER_UNIT_CREATE, 'name': 'Archive Shed', 'contact_phone': '9876504111'}


async def _login(client: AsyncClient) -> dict:
    from app.tests.conftest import login, tokens_email

    await register_and_verify(client)
    return await login(client, tokens_email(client))


async def test_trashed_unit_billing_list_and_purge_blocked(client: AsyncClient, seeded) -> None:
    tokens = await _login(client)
    headers = bearer(tokens)
    unit = await client.post('/api/v1/mitra/units', headers=headers, json=_UNIT)
    assert unit.status_code == 201, unit.text
    unit_id = unit.json()['id']

    await client.put(
        f'/api/v1/mitra/units/{unit_id}/daily-records',
        headers=headers,
        json={
            'record_date': '2026-01-15',
            'data': {'mortality': 0, 'good_eggs': 50, 'broken_eggs': 0, 'culls_removed': 0},
        },
    )
    sale = await client.post(
        f'/api/v1/mitra/units/{unit_id}/billing',
        headers=headers,
        json={
            'invoice_no': 'PT-ARCH-1',
            'sale_date': '2026-01-15',
            'buyer': 'Buyer',
            'item': 'Eggs',
            'quantity': '1',
            'qty_unit': 'tray',
            'rate_inr': '100',
            'bill_kind': 'eggs',
            'rate_unit': 'per_tray',
            'received_inr': '0',
            'balance_inr': '100',
        },
    )
    assert sale.status_code == 201, sale.text
    sale_id = sale.json()['id']

    trash = await client.delete(f'/api/v1/mitra/units/{unit_id}', headers=headers)
    assert trash.status_code == 204

    listed = await client.get(f'/api/v1/mitra/units/{unit_id}/billing', headers=headers)
    assert listed.status_code == 200, listed.text
    assert listed.json()['total'] >= 1

    blocked_purge = await client.delete(f'/api/v1/mitra/units/{unit_id}/purge', headers=headers)
    assert blocked_purge.status_code == 409
    assert blocked_purge.json()['error']['code'] == 'mitra_unit_billing_blocks_purge'

    blocked_delete = await client.delete(
        f'/api/v1/mitra/units/{unit_id}/billing/{sale_id}',
        headers=headers,
    )
    assert blocked_delete.status_code == 409
    assert blocked_delete.json()['error']['code'] == 'mitra_billing_use_void'


async def test_purge_allowed_when_no_billing(client: AsyncClient, seeded) -> None:
    tokens = await _login(client)
    headers = bearer(tokens)
    unit = await client.post('/api/v1/mitra/units', headers=headers, json=_UNIT)
    assert unit.status_code == 201, unit.text
    unit_id = unit.json()['id']
    await client.delete(f'/api/v1/mitra/units/{unit_id}', headers=headers)
    purge = await client.delete(f'/api/v1/mitra/units/{unit_id}/purge', headers=headers)
    assert purge.status_code == 204


async def test_billing_create_writes_audit_log(client: AsyncClient, seeded, db) -> None:
    tokens = await _login(client)
    headers = bearer(tokens)
    unit = await client.post('/api/v1/mitra/units', headers=headers, json=_UNIT)
    assert unit.status_code == 201, unit.text
    unit_id = unit.json()['id']
    await client.put(
        f'/api/v1/mitra/units/{unit_id}/daily-records',
        headers=headers,
        json={
            'record_date': '2026-01-15',
            'data': {'mortality': 0, 'good_eggs': 30, 'broken_eggs': 0, 'culls_removed': 0},
        },
    )
    created = await client.post(
        f'/api/v1/mitra/units/{unit_id}/billing',
        headers=headers,
        json={
            'invoice_no': 'PT-AUD-1',
            'sale_date': '2026-01-15',
            'buyer': 'Buyer',
            'item': 'Eggs',
            'quantity': '1',
            'qty_unit': 'tray',
            'rate_inr': '50',
            'bill_kind': 'eggs',
            'rate_unit': 'per_tray',
            'received_inr': '50',
            'balance_inr': '0',
        },
    )
    assert created.status_code == 201, created.text
    count = (
        await db.execute(
            select(func.count()).select_from(AuditLog).where(AuditLog.action == 'mitra.billing.sale.created')
        )
    ).scalar_one()
    assert count >= 1
