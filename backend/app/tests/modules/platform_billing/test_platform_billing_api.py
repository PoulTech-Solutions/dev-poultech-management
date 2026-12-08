from __future__ import annotations

import uuid

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.audit import AuditLog
from app.db.models.profile import UserProfile
from app.db.models.roles import Role
from app.db.models.users import User
from app.tests.conftest import bearer, new_email, register_and_verify, relogin, tokens_email


async def _promote(client: AsyncClient, db: AsyncSession, role_name: str) -> dict:
    email = tokens_email(client)
    role = (await db.execute(select(Role).where(Role.name == role_name))).scalar_one()
    user = (await db.execute(select(User).where(User.email == email))).scalar_one()
    user.role_id = role.id
    await db.commit()
    return await relogin(client, email)


async def _seed_plan(client: AsyncClient, admin_headers: dict) -> str:
    created = await client.post(
        '/api/v1/billing/admin/plans',
        headers=admin_headers,
        json={
            'code': 'basic',
            'name': 'Basic',
            'description': 'Farm Mitra access',
            'price_paise': 99900,
            'interval': 'year',
            'trial_days': 0,
            'features': {'mitra_purchased': True},
            'is_active': True,
        },
    )
    assert created.status_code == 201, created.text
    return created.json()['id']


async def test_mock_checkout_verify_activates_subscription(
    client: AsyncClient, seeded, db: AsyncSession
) -> None:
    await register_and_verify(client)
    farmer_email = tokens_email(client)
    farmer_tokens = await relogin(client, farmer_email)

    admin_client = AsyncClient(transport=client._transport, base_url=client.base_url, timeout=30.0)
    await register_and_verify(admin_client, email=new_email('admin'))
    admin_tokens = await _promote(admin_client, db, 'admin')
    plan_id = await _seed_plan(admin_client, bearer(admin_tokens))
    farmer_user = (await db.execute(select(User).where(User.email == farmer_email))).scalar_one()
    profile = (
        await db.execute(select(UserProfile).where(UserProfile.user_id == farmer_user.id))
    ).scalar_one()
    profile.mitra_purchased = False
    await db.commit()
    farmer_tokens = await relogin(client, farmer_email)

    checkout = await client.post(
        '/api/v1/billing/checkout',
        headers=bearer(farmer_tokens),
        json={'plan_id': plan_id, 'idempotency_key': uuid.uuid4().hex},
    )
    assert checkout.status_code == 200, checkout.text
    body = checkout.json()
    assert body['mock_mode'] is True
    order_id = body['order_id']

    verify = await client.post(
        '/api/v1/billing/checkout/verify',
        headers=bearer(farmer_tokens),
        json={
            'order_id': order_id,
            'razorpay_payment_id': f'pay_mock_{uuid.uuid4().hex[:16]}',
            'razorpay_order_id': body['razorpay_order_id'],
        },
    )
    assert verify.status_code == 200, verify.text
    assert verify.json()['status'] == 'paid'

    me = await client.get('/api/v1/me', headers=bearer(farmer_tokens))
    assert me.json().get('mitra_purchased') is True

    sub = await client.get('/api/v1/billing/subscription', headers=bearer(farmer_tokens))
    assert sub.status_code == 200
    assert sub.json()['status'] in {'active', 'trialing'}

    await admin_client.aclose()


async def test_admin_plan_crud(client: AsyncClient, seeded, db: AsyncSession) -> None:
    await register_and_verify(client)
    await _promote(client, db, 'admin')
    tokens = await relogin(client, tokens_email(client))
    headers = bearer(tokens)

    created = await client.post(
        '/api/v1/billing/admin/plans',
        headers=headers,
        json={
            'code': 'advance',
            'name': 'Advance',
            'price_paise': 199900,
            'interval': 'year',
            'features': {'mitra_purchased': True},
        },
    )
    assert created.status_code == 201
    plan_id = created.json()['id']

    patched = await client.patch(
        f'/api/v1/billing/admin/plans/{plan_id}',
        headers=headers,
        json={'name': 'Advance Plus', 'price_paise': 209900},
    )
    assert patched.status_code == 200
    assert patched.json()['name'] == 'Advance Plus'

    listed = await client.get('/api/v1/billing/admin/plans', headers=headers)
    assert listed.status_code == 200
    assert any(item['code'] == 'advance' for item in listed.json())


async def test_staff_subscriber_list(client: AsyncClient, seeded, db: AsyncSession) -> None:
    await register_and_verify(client)
    farmer_tokens = await relogin(client, tokens_email(client))

    admin_client = AsyncClient(transport=client._transport, base_url=client.base_url, timeout=30.0)
    await register_and_verify(admin_client, email=new_email('admin'))
    admin_tokens = await _promote(admin_client, db, 'admin')
    plan_id = await _seed_plan(admin_client, bearer(admin_tokens))

    checkout = await client.post(
        '/api/v1/billing/checkout',
        headers=bearer(farmer_tokens),
        json={'plan_id': plan_id, 'idempotency_key': uuid.uuid4().hex},
    )
    order_id = checkout.json()['order_id']
    await client.post(
        '/api/v1/billing/checkout/verify',
        headers=bearer(farmer_tokens),
        json={
            'order_id': order_id,
            'razorpay_payment_id': f'pay_mock_{uuid.uuid4().hex[:16]}',
            'razorpay_order_id': checkout.json()['razorpay_order_id'],
        },
    )

    await _promote(client, db, 'staff')
    staff_tokens = await relogin(client, tokens_email(client))
    subs = await client.get('/api/v1/billing/admin/subscribers', headers=bearer(staff_tokens))
    assert subs.status_code == 200, subs.text
    payload = subs.json()
    assert payload['total'] >= 1
    assert payload['items'][0]['status_label'] == 'Payment successful'

    await admin_client.aclose()


async def test_refund_request_approve_execute(client: AsyncClient, seeded, db: AsyncSession) -> None:
    await register_and_verify(client)
    farmer_tokens = await relogin(client, tokens_email(client))

    staff_client = AsyncClient(transport=client._transport, base_url=client.base_url, timeout=30.0)
    await register_and_verify(staff_client, email=new_email('staff'))
    staff_email = tokens_email(staff_client)
    staff_user = (await db.execute(select(User).where(User.email == staff_email))).scalar_one()
    staff_role = (await db.execute(select(Role).where(Role.name == 'staff'))).scalar_one()
    staff_user.role_id = staff_role.id
    await db.commit()

    admin_client = AsyncClient(transport=client._transport, base_url=client.base_url, timeout=30.0)
    await register_and_verify(admin_client, email=new_email('admin'))
    admin_tokens = await _promote(admin_client, db, 'admin')
    plan_id = await _seed_plan(admin_client, bearer(admin_tokens))

    checkout = await client.post(
        '/api/v1/billing/checkout',
        headers=bearer(farmer_tokens),
        json={'plan_id': plan_id, 'idempotency_key': uuid.uuid4().hex},
    )
    order_id = checkout.json()['order_id']
    await client.post(
        '/api/v1/billing/checkout/verify',
        headers=bearer(farmer_tokens),
        json={
            'order_id': order_id,
            'razorpay_payment_id': f'pay_mock_{uuid.uuid4().hex[:16]}',
            'razorpay_order_id': checkout.json()['razorpay_order_id'],
        },
    )

    payments = await admin_client.get(
        '/api/v1/billing/admin/payments',
        headers=bearer(admin_tokens),
    )
    payment = payments.json()['items'][0]
    payment_id = payment['id']
    staff_tokens = await relogin(staff_client, staff_email)

    requested = await staff_client.post(
        '/api/v1/billing/admin/refund-requests',
        headers=bearer(staff_tokens),
        json={
            'payment_id': payment_id,
            'amount_paise': payment['amount_paise'],
            'reason': 'Customer dispute',
        },
    )
    assert requested.status_code == 201, requested.text
    request_id = requested.json()['id']

    approved = await admin_client.post(
        f'/api/v1/billing/admin/refund-requests/{request_id}/approve',
        headers=bearer(admin_tokens),
        json={'assigned_executor_id': str(staff_user.id), 'approval_note': 'Proceed'},
    )
    assert approved.status_code == 200, approved.text

    executed = await staff_client.post(
        f'/api/v1/billing/admin/refund-requests/{request_id}/execute',
        headers=bearer(staff_tokens),
    )
    assert executed.status_code == 200, executed.text
    assert executed.json()['status'] == 'refunded'

    audit_count = (
        await db.execute(
            select(func.count()).select_from(AuditLog).where(AuditLog.action == 'billing.refund.executed')
        )
    ).scalar_one()
    assert audit_count >= 1

    await staff_client.aclose()
    await admin_client.aclose()


async def test_razorpay_webhook_empty_body_returns_validation_error(client: AsyncClient) -> None:
    response = await client.post('/api/v1/webhooks/razorpay', content=b'')
    assert response.status_code == 400
    assert response.json()['error']['code'] == 'validation_error'


async def test_razorpay_webhook_mock_accepts_json(client: AsyncClient) -> None:
    payload = {'event': 'payment.captured', 'payload': {'payment': {'entity': {'id': 'pay_mock_1'}}}}
    response = await client.post('/api/v1/webhooks/razorpay', json=payload)
    assert response.status_code == 200
    assert response.json()['status'] == 'accepted'
