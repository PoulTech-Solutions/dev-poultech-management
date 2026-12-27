from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models.platform_billing import PlatformSubscription
from app.db.models.roles import Role
from app.db.models.users import User
from app.modules.platform_billing.expiry import expire_subscriptions
from app.tests.conftest import bearer, new_email, register_and_verify, relogin

PLAN_PRICE = 100_000  # Rs 1,000 + 18% GST = Rs 1,180 payable


async def _new_user(client: AsyncClient, label: str) -> tuple[AsyncClient, dict, str]:
    c = AsyncClient(transport=client._transport, base_url=client.base_url, timeout=30.0)
    email = new_email(label)
    await register_and_verify(c, email=email)
    return c, await relogin(c, email), email


async def _admin(client: AsyncClient, db: AsyncSession) -> tuple[AsyncClient, dict]:
    c, _, email = await _new_user(client, 'admin')
    role = (await db.execute(select(Role).where(Role.name == 'admin'))).scalar_one()
    user = (await db.execute(select(User).where(User.email == email))).scalar_one()
    user.role_id = role.id
    await db.commit()
    return c, await relogin(c, email)


async def _plan(c: AsyncClient, headers: dict, interval: str = 'month') -> str:
    r = await c.post(
        '/api/v1/billing/admin/plans',
        headers=headers,
        json={
            'code': f'p{uuid.uuid4().hex[:8]}',
            'name': 'Test plan',
            'price_paise': PLAN_PRICE,
            'interval': interval,
            'trial_days': 0,
            'features': {'mitra_purchased': True},
            'is_active': True,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()['id']


async def _buy(c: AsyncClient, headers: dict, plan_id: str, *, use_wallet: bool = False) -> dict:
    r = await c.post(
        '/api/v1/billing/checkout',
        headers=headers,
        json={'plan_id': plan_id, 'idempotency_key': uuid.uuid4().hex, 'use_wallet': use_wallet},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    v = await c.post(
        '/api/v1/billing/checkout/verify',
        headers=headers,
        json={
            'order_id': body['order_id'],
            'razorpay_payment_id': f'pay_mock_{uuid.uuid4().hex[:16]}',
            'razorpay_order_id': body['razorpay_order_id'],
        },
    )
    assert v.status_code == 200, v.text
    return body


async def test_wallet_summary_creates_stable_code(client: AsyncClient, seeded) -> None:
    c, tokens, _ = await _new_user(client, 'w1')
    first = await c.get('/api/v1/wallet', headers=bearer(tokens))
    assert first.status_code == 200, first.text
    body = first.json()
    assert body['balance_paise'] == 0
    code = body['referral']['code']
    assert len(code) == 8
    assert code.isalnum()
    assert code.upper() == code
    again = await c.get('/api/v1/wallet', headers=bearer(tokens))
    assert again.json()['referral']['code'] == code
    assert body['referral']['can_apply_code'] is True
    await c.aclose()


async def test_referral_rewards_both_once_on_first_paid_plan(
    client: AsyncClient, seeded, db: AsyncSession
) -> None:
    admin, admin_tokens = await _admin(client, db)
    plan_id = await _plan(admin, bearer(admin_tokens))
    referrer, r_tokens, _ = await _new_user(client, 'ref')
    friend, f_tokens, _ = await _new_user(client, 'friend')
    code = (await referrer.get('/api/v1/wallet', headers=bearer(r_tokens))).json()['referral']['code']

    own = (await friend.get('/api/v1/wallet', headers=bearer(f_tokens))).json()['referral']['code']
    self_use = await friend.post(
        '/api/v1/wallet/referral/apply', headers=bearer(f_tokens), json={'code': own}
    )
    assert self_use.status_code == 400
    assert self_use.json()['error']['code'] == 'referral_self'

    unknown = await friend.post(
        '/api/v1/wallet/referral/apply', headers=bearer(f_tokens), json={'code': 'ZZZZ2222'}
    )
    assert unknown.status_code == 404

    applied = await friend.post(
        '/api/v1/wallet/referral/apply', headers=bearer(f_tokens), json={'code': code.lower()}
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()['referred_by_code'] == code
    twice = await friend.post('/api/v1/wallet/referral/apply', headers=bearer(f_tokens), json={'code': code})
    assert twice.status_code == 409

    pending = (await referrer.get('/api/v1/wallet', headers=bearer(r_tokens))).json()
    assert pending['referral']['pending_count'] == 1
    assert pending['balance_paise'] == 0

    await _buy(friend, bearer(f_tokens), plan_id)
    await _buy(friend, bearer(f_tokens), plan_id)  # renewal must not pay again

    r_wallet = (await referrer.get('/api/v1/wallet', headers=bearer(r_tokens))).json()
    f_wallet = (await friend.get('/api/v1/wallet', headers=bearer(f_tokens))).json()
    assert r_wallet['balance_paise'] == 10_000
    assert r_wallet['referral']['rewarded_count'] == 1
    assert f_wallet['balance_paise'] == 5_000
    assert f_wallet['referral']['can_apply_code'] is False
    for c in (admin, referrer, friend):
        await c.aclose()


async def test_checkout_with_wallet_caps_and_settles(client: AsyncClient, seeded, db: AsyncSession) -> None:
    admin, admin_tokens = await _admin(client, db)
    plan_id = await _plan(admin, bearer(admin_tokens))
    buyer, b_tokens, b_email = await _new_user(client, 'buyer')
    buyer_id = (await db.execute(select(User.id).where(User.email == b_email))).scalar_one()

    credit = await admin.post(
        f'/api/v1/wallet/admin/users/{buyer_id}/adjust',
        headers=bearer(admin_tokens),
        json={'amount_paise': 100_000, 'reason': 'Launch offer credit', 'idempotency_key': uuid.uuid4().hex},
    )
    assert credit.status_code == 200, credit.text
    assert credit.json()['balance_paise'] == 100_000

    body = await _buy(buyer, bearer(b_tokens), plan_id, use_wallet=True)
    payable = 118_000
    assert body['pricing']['gross_total_paise'] == payable
    assert body['pricing']['wallet_paise'] == payable // 2  # default cap 50%
    assert body['total_paise'] == payable - payable // 2

    wallet = (await buyer.get('/api/v1/wallet', headers=bearer(b_tokens))).json()
    assert wallet['balance_paise'] == 100_000 - payable // 2
    assert wallet['held_paise'] == 0
    assert any(e['kind'] == 'checkout_hold' and e['status'] == 'posted' for e in wallet['entries'])
    for c in (admin, buyer):
        await c.aclose()


async def test_abandoned_wallet_checkout_releases_hold(client: AsyncClient, seeded, db: AsyncSession) -> None:
    admin, admin_tokens = await _admin(client, db)
    plan_id = await _plan(admin, bearer(admin_tokens))
    buyer, b_tokens, b_email = await _new_user(client, 'hold')
    buyer_id = (await db.execute(select(User.id).where(User.email == b_email))).scalar_one()
    await admin.post(
        f'/api/v1/wallet/admin/users/{buyer_id}/adjust',
        headers=bearer(admin_tokens),
        json={'amount_paise': 20_000, 'reason': 'Support goodwill', 'idempotency_key': uuid.uuid4().hex},
    )
    r = await buyer.post(
        '/api/v1/billing/checkout',
        headers=bearer(b_tokens),
        json={'plan_id': plan_id, 'idempotency_key': uuid.uuid4().hex, 'use_wallet': True},
    )
    assert r.status_code == 200, r.text
    held = (await buyer.get('/api/v1/wallet', headers=bearer(b_tokens))).json()
    assert held['balance_paise'] == 0
    assert held['held_paise'] == 20_000

    from app.db.models.platform_billing import PlatformOrder

    order = await db.get(PlatformOrder, uuid.UUID(r.json()['order_id']))
    order.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await db.commit()
    freed = (await buyer.get('/api/v1/wallet', headers=bearer(b_tokens))).json()
    assert freed['balance_paise'] == 20_000
    assert freed['held_paise'] == 0
    for c in (admin, buyer):
        await c.aclose()


async def test_admin_debit_cannot_go_negative_and_is_idempotent(
    client: AsyncClient, seeded, db: AsyncSession
) -> None:
    admin, admin_tokens = await _admin(client, db)
    user, _, email = await _new_user(client, 'adj')
    user_id = (await db.execute(select(User.id).where(User.email == email))).scalar_one()
    url = f'/api/v1/wallet/admin/users/{user_id}/adjust'
    key = uuid.uuid4().hex
    for _ in range(2):
        r = await admin.post(
            url,
            headers=bearer(admin_tokens),
            json={'amount_paise': 5_000, 'reason': 'Goodwill', 'idempotency_key': key},
        )
        assert r.status_code == 200
    assert r.json()['balance_paise'] == 5_000
    too_much = await admin.post(
        url,
        headers=bearer(admin_tokens),
        json={'amount_paise': -6_000, 'reason': 'Correction', 'idempotency_key': uuid.uuid4().hex},
    )
    assert too_much.status_code == 400
    farmer = await user.post(url, headers=bearer(await relogin(user, email)), json={})
    assert farmer.status_code in (403, 422)
    for c in (admin, user):
        await c.aclose()


async def test_referral_settings_validation(client: AsyncClient, seeded, db: AsyncSession) -> None:
    admin, admin_tokens = await _admin(client, db)
    bad = await admin.put(
        '/api/v1/wallet/admin/settings',
        headers=bearer(admin_tokens),
        json={'enabled': True, 'referrer_reward_paise': 10_000_000},
    )
    assert bad.status_code == 422
    ok = await admin.put(
        '/api/v1/wallet/admin/settings',
        headers=bearer(admin_tokens),
        json={
            'enabled': True,
            'referrer_reward_paise': 20_000,
            'referee_reward_paise': 0,
            'wallet_max_checkout_percent': 100,
            'apply_window_days': 7,
        },
    )
    assert ok.status_code == 200, ok.text
    got = await admin.get('/api/v1/wallet/admin/settings', headers=bearer(admin_tokens))
    assert got.json()['referrer_reward_paise'] == 20_000
    await admin.aclose()


async def test_early_renewal_keeps_remaining_days_and_expiry_job(
    client: AsyncClient, seeded, db: AsyncSession
) -> None:
    admin, admin_tokens = await _admin(client, db)
    plan_id = await _plan(admin, bearer(admin_tokens))
    buyer, b_tokens, b_email = await _new_user(client, 'renew')
    buyer_id = (await db.execute(select(User.id).where(User.email == b_email))).scalar_one()

    await _buy(buyer, bearer(b_tokens), plan_id)
    first_end = (
        await db.execute(
            select(PlatformSubscription.current_period_end).where(PlatformSubscription.user_id == buyer_id)
        )
    ).scalar_one()
    await _buy(buyer, bearer(b_tokens), plan_id)
    db.expire_all()
    sub = (
        await db.execute(select(PlatformSubscription).where(PlatformSubscription.user_id == buyer_id))
    ).scalar_one()
    assert abs((sub.current_period_end - first_end) - timedelta(days=30)) < timedelta(minutes=1)

    sub.current_period_end = datetime.now(UTC) - timedelta(hours=1)
    await db.commit()
    assert await expire_subscriptions(db, get_settings()) >= 1
    db.expire_all()
    status = (
        await db.execute(select(PlatformSubscription.status).where(PlatformSubscription.user_id == buyer_id))
    ).scalar_one()
    assert status == 'expired'
    for c in (admin, buyer):
        await c.aclose()


def _actor(user_id: uuid.UUID, role: str = 'super_admin'):
    from app.core.deps import CurrentUserData

    return CurrentUserData(
        user_id=user_id,
        role=role,
        is_active=True,
        is_email_verified=True,
        permission_codes=frozenset(),
        session_id=None,
        token_pcat=0,
        pwd_epoch='0',
    )


async def test_webhook_capture_settles_hold_and_rewards_referrer(
    client: AsyncClient, seeded, db: AsyncSession
) -> None:
    from app.modules.platform_billing.repository import PlatformBillingRepository
    from app.modules.platform_billing.service import PlatformBillingService

    admin, admin_tokens = await _admin(client, db)
    plan_id = await _plan(admin, bearer(admin_tokens))
    referrer, r_tokens, _ = await _new_user(client, 'whref')
    buyer, b_tokens, b_email = await _new_user(client, 'whbuy')
    buyer_id = (await db.execute(select(User.id).where(User.email == b_email))).scalar_one()
    code = (await referrer.get('/api/v1/wallet', headers=bearer(r_tokens))).json()['referral']['code']
    applied = await buyer.post('/api/v1/wallet/referral/apply', headers=bearer(b_tokens), json={'code': code})
    assert applied.status_code == 200, applied.text
    await admin.post(
        f'/api/v1/wallet/admin/users/{buyer_id}/adjust',
        headers=bearer(admin_tokens),
        json={'amount_paise': 30_000, 'reason': 'Support goodwill', 'idempotency_key': uuid.uuid4().hex},
    )
    r = await buyer.post(
        '/api/v1/billing/checkout',
        headers=bearer(b_tokens),
        json={'plan_id': plan_id, 'idempotency_key': uuid.uuid4().hex, 'use_wallet': True},
    )
    body = r.json()
    assert body['pricing']['wallet_paise'] == 30_000
    payload = {
        'payload': {
            'payment': {
                'entity': {
                    'id': f'pay_wh_{uuid.uuid4().hex[:12]}',
                    'order_id': body['razorpay_order_id'],
                    'amount': body['total_paise'],
                }
            }
        }
    }
    service = PlatformBillingService(PlatformBillingRepository(db), get_settings())
    event = f'evt_{uuid.uuid4().hex[:12]}'
    await service.process_webhook_payload(event, payload)
    await service.process_webhook_payload(event, payload)  # replay is a no-op

    buyer_wallet = (await buyer.get('/api/v1/wallet', headers=bearer(b_tokens))).json()
    assert buyer_wallet['balance_paise'] == 5_000  # 30,000 spent, 5,000 welcome reward
    assert buyer_wallet['held_paise'] == 0
    ref_wallet = (await referrer.get('/api/v1/wallet', headers=bearer(r_tokens))).json()
    assert ref_wallet['balance_paise'] == 10_000
    late = await buyer.post(
        '/api/v1/billing/checkout/verify',
        headers=bearer(b_tokens),
        json={
            'order_id': body['order_id'],
            'razorpay_payment_id': 'pay_mock_late',
            'razorpay_order_id': body['razorpay_order_id'],
        },
    )
    assert late.json()['status'] == 'already_paid'
    for c in (admin, referrer, buyer):
        await c.aclose()


async def test_full_refund_returns_wallet_part_and_reverses_reward(
    client: AsyncClient, seeded, db: AsyncSession
) -> None:
    from app.db.models.platform_billing import PlatformPayment
    from app.modules.platform_billing.repository import PlatformBillingRepository
    from app.modules.platform_billing.schemas import RefundApproveRequest, RefundRequestCreate
    from app.modules.platform_billing.service import PlatformBillingService

    (
        admin,
        admin_tokens,
    ) = await _admin(client, db)
    plan_id = await _plan(admin, bearer(admin_tokens))
    referrer, r_tokens, r_email = await _new_user(client, 'rfref')
    buyer, b_tokens, b_email = await _new_user(client, 'rfbuy')
    buyer_id = (await db.execute(select(User.id).where(User.email == b_email))).scalar_one()
    referrer_id = (await db.execute(select(User.id).where(User.email == r_email))).scalar_one()
    code = (await referrer.get('/api/v1/wallet', headers=bearer(r_tokens))).json()['referral']['code']
    await buyer.post('/api/v1/wallet/referral/apply', headers=bearer(b_tokens), json={'code': code})
    await admin.post(
        f'/api/v1/wallet/admin/users/{buyer_id}/adjust',
        headers=bearer(admin_tokens),
        json={'amount_paise': 20_000, 'reason': 'Support goodwill', 'idempotency_key': uuid.uuid4().hex},
    )
    await _buy(buyer, bearer(b_tokens), plan_id, use_wallet=True)
    payment = (
        await db.execute(select(PlatformPayment).where(PlatformPayment.user_id == buyer_id))
    ).scalar_one()

    service = PlatformBillingService(PlatformBillingRepository(db), get_settings())
    staff = _actor(referrer_id)
    req = await service.request_refund(
        staff,
        RefundRequestCreate(payment_id=payment.id, amount_paise=payment.amount_paise, reason='Changed mind'),
    )
    admin_id = (await db.execute(select(User.id).where(User.role_id.is_not(None)).limit(1))).scalar_one()
    await service.approve_refund(
        _actor(admin_id), req.id, RefundApproveRequest(assigned_executor_id=admin_id, approval_note='ok')
    )
    done = await service.execute_refund(_actor(admin_id), req.id)
    assert done['status'] == 'refunded'
    again = await service.execute_refund(_actor(admin_id), req.id)
    assert again['status'] == 'already_refunded'

    buyer_wallet = (await buyer.get('/api/v1/wallet', headers=bearer(b_tokens))).json()
    # 20,000 used, 5,000 welcome credited then taken back, 20,000 returned.
    assert buyer_wallet['balance_paise'] == 20_000
    ref_wallet = (await referrer.get('/api/v1/wallet', headers=bearer(r_tokens))).json()
    assert ref_wallet['balance_paise'] == 0
    for c in (admin, referrer, buyer):
        await c.aclose()
