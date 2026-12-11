from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.marketplace import MarketplaceProduct
from app.tests.conftest import bearer, login, register_and_verify, tokens_email

pytestmark = pytest.mark.asyncio


async def _buyer(client: AsyncClient) -> dict[str, str]:
    await register_and_verify(client)
    tokens = await login(client, tokens_email(client))
    return bearer(tokens)


async def _product(db: AsyncSession, *, stock: int = 4) -> uuid.UUID:
    row = MarketplaceProduct(
        name='Starter feed',
        category='Feed',
        description='Bag',
        price_paise=10_000,
        unit='bag',
        stock_qty=stock,
        stock_status='in_stock',
        dealer_name='Pune Agro',
        dealer_phone='9876543210',
        status='active',
    )
    db.add(row)
    await db.commit()
    return row.id


async def test_catalogue_requires_auth(client: AsyncClient) -> None:
    response = await client.get('/api/v1/marketplace/products')
    assert response.status_code == 401


async def test_catalogue_is_paged(client: AsyncClient, seeded, db: AsyncSession) -> None:
    headers = await _buyer(client)
    product_id = await _product(db)
    response = await client.get(
        '/api/v1/marketplace/products',
        params={'limit': 20, 'offset': 0},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['limit'] == 20
    assert body['offset'] == 0
    assert body['total'] >= 1
    assert any(item['id'] == str(product_id) for item in body['items'])


async def test_checkout_verify_and_repeat_key(client: AsyncClient, seeded, db: AsyncSession) -> None:
    headers = await _buyer(client)
    product_id = await _product(db, stock=2)
    added = await client.put(
        '/api/v1/marketplace/cart/items',
        json={'product_id': str(product_id), 'quantity': 1},
        headers=headers,
    )
    assert added.status_code == 200, added.text

    key = 'checkout-key-0001'
    first = await client.post(
        '/api/v1/marketplace/checkout',
        json={'phone': '9876543210', 'idempotency_key': key},
        headers=headers,
    )
    assert first.status_code == 200, first.text
    assert first.json()['mock_mode'] is True
    assert first.json()['checkout_id']
    assert first.json()['order_ids']
    order_id = first.json()['order_id']

    again = await client.post(
        '/api/v1/marketplace/checkout',
        json={'phone': '9876543210', 'idempotency_key': key},
        headers=headers,
    )
    assert again.status_code == 200, again.text
    assert again.json()['order_id'] == order_id
    assert again.json()['checkout_id'] == first.json()['checkout_id']

    paid = await client.post(
        '/api/v1/marketplace/checkout/verify',
        json={'order_id': order_id, 'razorpay_payment_id': 'pay_mock_ok', 'payment_method': 'upi'},
        headers=headers,
    )
    assert paid.status_code == 200, paid.text
    assert paid.json()['status'] == 'paid'
    assert paid.json()['payment_status'] == 'captured'
    assert paid.json()['checkout_id'] == first.json()['checkout_id']

    notes = await client.get('/api/v1/marketplace/notifications', headers=headers)
    assert notes.status_code == 200, notes.text

    empty = await client.post(
        '/api/v1/marketplace/checkout',
        json={'phone': '9876543210', 'idempotency_key': 'checkout-key-0002'},
        headers=headers,
    )
    assert empty.status_code == 400
    assert empty.json()['error']['code'] == 'cart_empty'


async def test_verify_rejects_when_stock_is_gone(
    client: AsyncClient, seeded, db: AsyncSession
) -> None:
    headers = await _buyer(client)
    product_id = await _product(db, stock=1)
    added = await client.put(
        '/api/v1/marketplace/cart/items',
        json={'product_id': str(product_id), 'quantity': 1},
        headers=headers,
    )
    assert added.status_code == 200, added.text
    started = await client.post(
        '/api/v1/marketplace/checkout',
        json={'phone': '9876543210', 'idempotency_key': 'checkout-key-0003'},
        headers=headers,
    )
    assert started.status_code == 200, started.text
    product = await db.get(MarketplaceProduct, product_id)
    assert product is not None
    product.stock_qty = 0
    await db.commit()

    paid = await client.post(
        '/api/v1/marketplace/checkout/verify',
        json={
            'order_id': started.json()['order_id'],
            'razorpay_payment_id': 'pay_mock_ok',
            'payment_method': 'upi',
        },
        headers=headers,
    )
    assert paid.status_code == 409
    assert paid.json()['error']['code'] == 'insufficient_stock'
