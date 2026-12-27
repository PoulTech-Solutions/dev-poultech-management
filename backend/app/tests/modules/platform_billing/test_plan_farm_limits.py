from __future__ import annotations

import uuid

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.platform_billing.service import PlatformBillingService
from app.tests.conftest import bearer, new_email, register_and_verify, relogin, tokens_email
from app.tests.modules.mitra.payloads import LAYER_UNIT_CREATE
from app.tests.modules.platform_billing.test_platform_billing_api import _promote

PLANS = '/api/v1/billing/admin/plans'


def test_discounts_apply_one_after_another() -> None:
    class Coupon:
        percent_off = 10
        amount_off_paise = None

    subtotal, discount, tax, total = PlatformBillingService.compute_pricing(
        100_000, coupon=Coupon(), user_discount_pct=0, gst_bps=1800, plan_discount_pct=20
    )
    assert (subtotal, discount, tax, total) == (100_000, 28_000, 12_960, 84_960)


def _plan(code: str, farms: int | None, **extra) -> dict:
    base = {'code': code, 'name': code, 'price_paise': 99900, 'interval': 'month'}
    return {**base, 'farm_limit': farms, **extra}


async def _buy(client: AsyncClient, auth: dict, plan_id: str):
    checkout = await client.post(
        '/api/v1/billing/checkout',
        headers=auth,
        json={'plan_id': plan_id, 'idempotency_key': uuid.uuid4().hex},
    )
    if checkout.status_code != 200:
        return checkout
    body = checkout.json()
    return await client.post(
        '/api/v1/billing/checkout/verify',
        headers=auth,
        json={
            'order_id': body['order_id'],
            'razorpay_payment_id': f'pay_mock_{uuid.uuid4().hex[:16]}',
            'razorpay_order_id': body['razorpay_order_id'],
        },
    )


async def test_plan_farm_limit_and_offer(client: AsyncClient, seeded, db: AsyncSession) -> None:
    await register_and_verify(client)
    farmer = tokens_email(client)
    admin_client = AsyncClient(transport=client._transport, base_url=client.base_url, timeout=30.0)
    await register_and_verify(admin_client, email=new_email('admin'))
    admin = bearer(await _promote(admin_client, db, 'admin'))

    one = await admin_client.post(PLANS, headers=admin, json=_plan('farm-1', 1, discount_percent=10))
    assert one.status_code == 201, one.text
    assert (one.json()['farm_limit'], one.json()['discount_percent']) == (1, 10)
    assert one.json()['offer_price_paise'] == 89910
    two = await admin_client.post(PLANS, headers=admin, json=_plan('farm-2', 2))
    bad = await admin_client.post(PLANS, headers=admin, json=_plan('farm-x', 1, discount_percent=95))
    assert bad.status_code == 422
    # The same code can be reused any number of times; each is a new version.
    versions = [
        (await admin_client.post(PLANS, headers=admin, json=_plan('reuse', 1))).json()['version']
        for _ in range(3)
    ]
    assert versions == [1, 2, 3]

    auth = bearer(await relogin(client, farmer))
    bought = await _buy(client, auth, one.json()['id'])
    assert bought.status_code == 200, bought.text
    auth = bearer(await relogin(client, farmer))

    first = await client.post('/api/v1/mitra/units', headers=auth, json=LAYER_UNIT_CREATE)
    assert first.status_code == 201, first.text
    second_farm = {**LAYER_UNIT_CREATE, 'name': 'Second'}
    blocked = await client.post('/api/v1/mitra/units', headers=auth, json=second_farm)
    assert blocked.status_code == 409
    assert blocked.json()['error']['code'] == 'mitra_farm_limit'

    # Sheds on an existing farm are not farms.
    shed = await client.post(
        f'/api/v1/mitra/farms/{first.json()["farm_id"]}/sheds',
        headers=auth,
        json={'farm_type': 'layer', 'birds_placed': 100, 'hatch_date': '2026-01-01'},
    )
    assert shed.status_code == 201, shed.text

    assert (await _buy(client, auth, two.json()['id'])).status_code == 200
    assert (await client.post('/api/v1/mitra/units', headers=auth, json=second_farm)).status_code == 201
    sub = (await client.get('/api/v1/billing/subscription', headers=auth)).json()
    assert (sub['farm_limit'], sub['farms_used']) == (2, 2)

    # Two farms cannot move down to the one-farm plan.
    down = await _buy(client, auth, one.json()['id'])
    assert down.status_code == 409
    assert down.json()['error']['code'] == 'billing_plan_farm_limit'

    # A plan with subscribers keeps its farm count, but its offer can change.
    url = f'{PLANS}/{two.json()["id"]}'
    locked = await admin_client.patch(url, headers=admin, json={'farm_limit': 5})
    assert locked.status_code == 409
    offer = await admin_client.patch(url, headers=admin, json={'discount_percent': 25})
    assert offer.status_code == 200, offer.text
    assert (offer.json()['farm_limit'], offer.json()['discount_percent']) == (2, 25)
