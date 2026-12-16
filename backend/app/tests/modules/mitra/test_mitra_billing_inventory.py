from __future__ import annotations

from decimal import Decimal

from httpx import AsyncClient

from app.tests.conftest import bearer, register_and_verify
from app.tests.modules.mitra.payloads import LAYER_UNIT_CREATE

_UNIT = {**LAYER_UNIT_CREATE, 'name': 'Stock Shed', 'contact_phone': '9876504999'}


async def _login(client: AsyncClient) -> dict:
    from app.tests.conftest import login, tokens_email

    await register_and_verify(client)
    return await login(client, tokens_email(client))


async def test_billing_inventory_sync_and_stock_guard(client: AsyncClient, seeded) -> None:
    tokens = await _login(client)
    headers = bearer(tokens)
    unit = await client.post('/api/v1/mitra/units', headers=headers, json=_UNIT)
    assert unit.status_code == 201, unit.text
    unit_id = unit.json()['id']

    daily = await client.put(
        f'/api/v1/mitra/units/{unit_id}/daily-records',
        headers=headers,
        json={
            'record_date': '2026-01-15',
            'data': {'mortality': 0, 'good_eggs': 100, 'broken_eggs': 4, 'culls_removed': 6},
        },
    )
    assert daily.status_code == 200, daily.text

    inv = await client.get(f'/api/v1/mitra/units/{unit_id}/billing-inventory', headers=headers)
    assert inv.status_code == 200, inv.text
    body = inv.json()
    assert body['eggs_available'] == 100
    assert body['culls_stock'] == 6

    sale = await client.post(
        f'/api/v1/mitra/units/{unit_id}/billing',
        headers=headers,
        json={
            'invoice_no': 'EGG-001',
            'sale_date': '2026-01-15',
            'buyer': 'Local buyer',
            'item': 'Table eggs',
            'quantity': '1',
            'qty_unit': 'tray',
            'rate_inr': '200',
            'bill_kind': 'eggs',
            'rate_unit': 'per_tray',
            'hamali_inr': '25',
            'transport_inr': '10',
            'received_inr': '235',
            'balance_inr': '0',
        },
    )
    assert sale.status_code == 201, sale.text
    saved = sale.json()
    assert Decimal(saved['amount_inr']) == Decimal('235.00')
    assert saved['bill_kind'] == 'eggs'

    inv2 = await client.get(f'/api/v1/mitra/units/{unit_id}/billing-inventory', headers=headers)
    assert inv2.json()['eggs_available'] == 70

    blocked = await client.post(
        f'/api/v1/mitra/units/{unit_id}/billing',
        headers=headers,
        json={
            'invoice_no': 'EGG-002',
            'sale_date': '2026-01-16',
            'buyer': 'Local buyer',
            'item': 'Table eggs',
            'quantity': '3',
            'qty_unit': 'tray',
            'rate_inr': '200',
            'bill_kind': 'eggs',
            'rate_unit': 'per_tray',
        },
    )
    assert blocked.status_code == 400
    assert blocked.json()['error']['code'] == 'mitra_billing_insufficient_eggs'

async def test_billing_customers_list_and_create(client: AsyncClient, seeded) -> None:
    tokens = await _login(client)
    headers = bearer(tokens)

    empty = await client.get('/api/v1/mitra/billing-customers', headers=headers)
    assert empty.status_code == 200
    assert empty.json()['total'] == 0

    created = await client.post(
        '/api/v1/mitra/billing-customers',
        headers=headers,
        json={
            'name': 'Aarav Traders',
            'contact_phone': '9876543210',
            'address': 'Pune, MH',
            'email': 'aarav@example.com',
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()['name'] == 'Aarav Traders'

    listed = await client.get(
        '/api/v1/mitra/billing-customers',
        headers=headers,
        params={'q': 'Aarav'},
    )
    assert listed.status_code == 200
    assert listed.json()['total'] == 1
    assert listed.json()['items'][0]['email'] == 'aarav@example.com'


async def test_void_billing_restores_egg_stock(client: AsyncClient, seeded) -> None:
    tokens = await _login(client)
    headers = bearer(tokens)
    unit = await client.post('/api/v1/mitra/units', headers=headers, json=_UNIT)
    assert unit.status_code == 201
    unit_id = unit.json()['id']

    await client.put(
        f'/api/v1/mitra/units/{unit_id}/daily-records',
        headers=headers,
        json={'record_date': '2026-01-20', 'data': {'good_eggs': 60}},
    )

    sale = await client.post(
        f'/api/v1/mitra/units/{unit_id}/billing',
        headers=headers,
        json={
            'invoice_no': 'VOID-1',
            'sale_date': '2026-01-20',
            'buyer': 'Buyer',
            'item': 'Eggs',
            'quantity': '1',
            'qty_unit': 'tray',
            'rate_inr': '100',
            'bill_kind': 'eggs',
            'rate_unit': 'per_tray',
            'party_contact_phone': '9876543210',
            'party_address': 'Pune',
        },
    )
    assert sale.status_code == 201, sale.text
    inv_before = await client.get(f'/api/v1/mitra/units/{unit_id}/billing-inventory', headers=headers)
    assert inv_before.json()['eggs_available'] == 30

    voided = await client.post(
        f'/api/v1/mitra/units/{unit_id}/billing/void',
        headers=headers,
        json={'invoice_no': 'VOID-1'},
    )
    assert voided.status_code == 200, voided.text
    assert voided.json()['items'][0]['voided_at'] is not None

    inv_after = await client.get(f'/api/v1/mitra/units/{unit_id}/billing-inventory', headers=headers)
    assert inv_after.json()['eggs_available'] == 60


async def test_legacy_tray_sale_infers_egg_stock(client: AsyncClient, seeded) -> None:
    tokens = await _login(client)
    headers = bearer(tokens)
    unit = await client.post('/api/v1/mitra/units', headers=headers, json=_UNIT)
    unit_id = unit.json()['id']
    await client.put(
        f'/api/v1/mitra/units/{unit_id}/daily-records',
        headers=headers,
        json={'record_date': '2026-02-01', 'data': {'good_eggs': 30}},
    )
    legacy = await client.post(
        f'/api/v1/mitra/units/{unit_id}/billing',
        headers=headers,
        json={
            'invoice_no': 'LEG-1',
            'sale_date': '2026-02-01',
            'buyer': 'Buyer',
            'item': 'Eggs tray',
            'quantity': '1',
            'qty_unit': 'tray',
            'rate_inr': '90',
            'bill_kind': 'eggs',
            'rate_unit': 'per_tray',
        },
    )
    assert legacy.status_code == 201, legacy.text
    inv = await client.get(f'/api/v1/mitra/units/{unit_id}/billing-inventory', headers=headers)
    assert inv.json()['eggs_available'] == 0


async def test_culls_billing_and_partial_payment(client: AsyncClient, seeded) -> None:
    tokens = await _login(client)
    headers = bearer(tokens)
    unit = await client.post('/api/v1/mitra/units', headers=headers, json=_UNIT)
    unit_id = unit.json()['id']

    await client.put(
        f'/api/v1/mitra/units/{unit_id}/daily-records',
        headers=headers,
        json={'record_date': '2026-03-10', 'data': {'culls_removed': 8}},
    )

    sale = await client.post(
        f'/api/v1/mitra/units/{unit_id}/billing',
        headers=headers,
        json={
            'invoice_no': 'CULL-1',
            'sale_date': '2026-03-10',
            'buyer': 'Buyer',
            'item': 'Layer culls',
            'quantity': '3',
            'qty_unit': 'birds',
            'rate_inr': '120',
            'bill_kind': 'culls',
            'rate_unit': 'per_bird',
            'received_inr': '200',
            'balance_inr': '160',
        },
    )
    assert sale.status_code == 201, sale.text
    body = sale.json()
    assert Decimal(body['balance_inr']) == Decimal('160.00')
    assert Decimal(body['received_inr']) == Decimal('200.00')

    inv = await client.get(f'/api/v1/mitra/units/{unit_id}/billing-inventory', headers=headers)
    assert inv.json()['culls_stock'] == 5


async def test_bill_create_upserts_customer_party_fields(client: AsyncClient, seeded) -> None:
    tokens = await _login(client)
    headers = bearer(tokens)
    unit = await client.post('/api/v1/mitra/units', headers=headers, json=_UNIT)
    unit_id = unit.json()['id']

    await client.put(
        f'/api/v1/mitra/units/{unit_id}/daily-records',
        headers=headers,
        json={'record_date': '2026-04-02', 'data': {'good_eggs': 50}},
    )

    sale = await client.post(
        f'/api/v1/mitra/units/{unit_id}/billing',
        headers=headers,
        json={
            'invoice_no': 'PTY-1',
            'sale_date': '2026-04-02',
            'buyer': 'Riya Traders',
            'item': 'Eggs',
            'quantity': '1',
            'qty_unit': 'tray',
            'rate_inr': '150',
            'bill_kind': 'eggs',
            'rate_unit': 'per_tray',
            'party_contact_phone': '9988776655',
            'party_address': 'Nashik',
            'party_email': 'riya@example.com',
        },
    )
    assert sale.status_code == 201, sale.text

    listed = await client.get(
        '/api/v1/mitra/billing-customers',
        headers=headers,
        params={'q': 'Riya'},
    )
    assert listed.status_code == 200
    match = next(
        item for item in listed.json()['items'] if item['name'].casefold() == 'riya traders'.casefold()
    )
    assert match['contact_phone'] == '9988776655'
    assert match['address'] == 'Nashik'
    assert match['email'] == 'riya@example.com'
