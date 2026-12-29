from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.config import Settings
from app.core.deps import CurrentUserData
from app.core.exceptions import AppError, ConflictError, ForbiddenError, NotFoundError
from app.db.models.audit import AuditLog
from app.db.models.platform_billing import (
    PlatformBillingSetting,
    PlatformCheckoutLead,
    PlatformCoupon,
    PlatformOrder,
    PlatformPayment,
    PlatformPlan,
    PlatformRefundRequest,
    PlatformUserCheckoutDiscount,
)
from app.db.models.profile import UserProfile
from app.db.models.roles import Role
from app.db.models.users import User
from app.modules.platform_billing.constants import (
    SUCCESS_USER_MESSAGE,
    LeadEventType,
    OrderStatus,
    PaymentStatus,
    RefundRequestStatus,
    SubscriptionStatus,
)
from app.modules.platform_billing.expiry import expire_subscriptions
from app.modules.platform_billing.human_messages import order_status_label, payment_status_label
from app.modules.platform_billing.limits import (
    count_owner_farms,
    owner_farm_limit,
    plan_discount_percent,
    plan_farm_limit,
)
from app.modules.platform_billing.provider import PaymentProvider, get_payment_provider
from app.modules.platform_billing.repository import PlatformBillingRepository
from app.modules.platform_billing.schemas import (
    CheckoutRequest,
    CheckoutResponse,
    CheckoutVerifyRequest,
    CouponCreateRequest,
    LeadListItem,
    LeadListResponse,
    PaymentListItem,
    PaymentListResponse,
    PlanAdminResponse,
    PlanCreateRequest,
    PlanPublicResponse,
    PlanUpdateRequest,
    RefundApproveRequest,
    RefundRejectRequest,
    RefundRequestCreate,
    RefundRequestItem,
    SubscriberListItem,
    SubscriberListResponse,
    SubscriptionResponse,
    UserCheckoutDiscountRequest,
)
from app.modules.wallet.constants import REFERRAL_SETTINGS_KEY
from app.modules.wallet.schemas import ReferralSettings
from app.modules.wallet.service import WalletService

log = structlog.get_logger()


class PlatformBillingService:
    def __init__(
        self,
        repo: PlatformBillingRepository,
        settings: Settings,
        provider: PaymentProvider | None = None,
    ) -> None:
        self._repo = repo
        self._settings = settings
        self._provider = provider or get_payment_provider(settings)
        self._db = repo._db
        self._wallet = WalletService(self._db)

    async def _audit(
        self,
        actor_id: uuid.UUID | None,
        action: str,
        *,
        target_type: str,
        target_id: str,
        details: dict | None = None,
    ) -> None:
        self._db.add(
            AuditLog(
                actor_id=actor_id,
                action=action,
                target_type=target_type,
                target_id=target_id,
                details=details or {},
            )
        )

    async def list_public_plans(self) -> list[PlanPublicResponse]:
        rows = await self._repo.list_active_plans()
        return [PlanPublicResponse.model_validate(r) for r in rows]

    @staticmethod
    def compute_pricing(
        price_paise: int,
        *,
        coupon: PlatformCoupon | None,
        user_discount_pct: int,
        gst_bps: int,
        plan_discount_pct: int = 0,
    ) -> tuple[int, int, int, int]:
        # Order: plan offer, then coupon, then the user's own discount; each on what is left.
        subtotal = price_paise
        discount = subtotal * plan_discount_pct // 100
        if coupon:
            if coupon.percent_off:
                discount += (subtotal - discount) * coupon.percent_off // 100
            elif coupon.amount_off_paise:
                discount += min(coupon.amount_off_paise, subtotal - discount)
        after_coupon = max(0, subtotal - discount)
        if user_discount_pct > 0:
            discount += after_coupon * user_discount_pct // 100
        taxable = max(0, subtotal - discount)
        tax = taxable * gst_bps // 10_000
        total = taxable + tax
        return subtotal, discount, tax, total

    async def start_checkout(self, user: CurrentUserData, payload: CheckoutRequest) -> CheckoutResponse:
        existing = await self._repo.get_order_by_idempotency(payload.idempotency_key)
        if existing and existing.user_id == user.user_id:
            return await self._checkout_response(existing)

        plan = await self._repo.get_plan(payload.plan_id)
        if plan is None or not plan.is_active or plan.deleted_at is not None:
            raise AppError('Plan is not available', code='billing_plan_invalid')
        limit = plan_farm_limit(plan.features)
        if limit is not None:
            farms = await count_owner_farms(self._db, user.user_id)
            if farms > limit:
                raise ConflictError(
                    f'You have {farms} farms but this plan allows {limit}. Choose a bigger plan.',
                    code='billing_plan_farm_limit',
                )

        coupon = None
        if payload.coupon_code:
            coupon = await self._repo.get_coupon(payload.coupon_code)
            if coupon is None or not coupon.is_active:
                raise AppError('Coupon is invalid', code='billing_coupon_invalid')

        user_disc = await self._repo.active_user_discount(user.user_id)
        pct = user_disc.percent_off if user_disc else 0
        subtotal, discount, tax, total = self.compute_pricing(
            plan.price_paise,
            coupon=coupon,
            user_discount_pct=pct,
            gst_bps=self._settings.billing_gst_rate_bps,
            plan_discount_pct=plan_discount_percent(plan.features),
        )
        # The wallet is a way to pay, not a discount: GST stays on the full plan price.
        wallet_paise = await self._wallet.plan_wallet_use(user.user_id, total) if payload.use_wallet else 0
        order_id = uuid.uuid4()
        gw = self._provider.create_order(amount_paise=total - wallet_paise, receipt=str(order_id))
        expires = datetime.now(UTC) + timedelta(minutes=self._settings.billing_checkout_ttl_minutes)
        order = PlatformOrder(
            id=order_id,
            user_id=user.user_id,
            plan_id=plan.id,
            status=OrderStatus.PENDING,
            subtotal_paise=subtotal,
            discount_paise=discount,
            tax_paise=tax,
            total_paise=total - wallet_paise,
            wallet_paise=wallet_paise,
            coupon_id=coupon.id if coupon else None,
            idempotency_key=payload.idempotency_key,
            gateway_order_id=gw.gateway_order_id,
            renewal_mode=payload.renewal_mode,
            expires_at=expires,
        )
        self._db.add(order)
        await self._db.flush()
        if wallet_paise:
            held = await self._wallet.hold_for_order(order, wallet_paise)
            if held != wallet_paise:
                # Balance moved between preview and lock (another checkout): do not guess.
                await self._db.rollback()
                raise ConflictError(
                    'Your wallet balance changed. Please start the checkout again.',
                    code='billing_wallet_changed',
                )
        self._db.add(
            PlatformCheckoutLead(
                user_id=user.user_id,
                event_type=LeadEventType.STARTED_CHECKOUT,
                plan_id=plan.id,
                order_id=order.id,
                detail_message='Checkout started',
            )
        )
        await self._db.commit()
        log.info('billing_checkout_started', user_id=str(user.user_id), order_id=str(order.id))
        return await self._checkout_response(order)

    async def _checkout_response(self, order: PlatformOrder) -> CheckoutResponse:
        mock = self._provider.mock_mode
        return CheckoutResponse(
            order_id=order.id,
            total_paise=order.total_paise,
            currency=order.currency,
            razorpay_order_id=order.gateway_order_id,
            razorpay_key_id=self._settings.razorpay_key_id or None,
            mock_mode=mock,
            expires_at=order.expires_at,
            pricing={
                'subtotal_paise': order.subtotal_paise,
                'discount_paise': order.discount_paise,
                'tax_paise': order.tax_paise,
                'gross_total_paise': order.total_paise + order.wallet_paise,
                'wallet_paise': order.wallet_paise,
                'total_paise': order.total_paise,
            },
        )

    async def verify_checkout(self, user: CurrentUserData, payload: CheckoutVerifyRequest) -> dict:
        order = await self._repo.get_order_for_update(payload.order_id)
        if order is None or order.user_id != user.user_id:
            raise NotFoundError('Order not found', code='billing_order_not_found')
        if order.status == OrderStatus.PAID:
            return {'status': 'already_paid', 'order_id': str(order.id)}
        if order.expires_at and order.expires_at < datetime.now(UTC):
            order.status = OrderStatus.EXPIRED
            await self._db.commit()
            raise AppError('Checkout expired', code='billing_checkout_expired')

        gw_order = payload.razorpay_order_id or order.gateway_order_id or ''
        if not self._provider.verify_payment_signature(
            order_id=gw_order,
            payment_id=payload.razorpay_payment_id,
            signature=payload.razorpay_signature,
        ):
            raise AppError('Payment verification failed', code='billing_payment_invalid')

        if order.status != OrderStatus.PENDING:
            raise AppError('This checkout can no longer be paid', code='billing_checkout_expired')
        payment = await self._capture_order(
            order, gateway_payment_id=payload.razorpay_payment_id, actor_id=user.user_id
        )
        await self._db.commit()
        await self._refresh_profile_cache(user)
        log.info('billing_checkout_verified', user_id=str(user.user_id), payment_id=str(payment.id))
        return {'status': 'paid', 'payment_id': str(payment.id), 'order_id': str(order.id)}

    async def _capture_order(
        self, order: PlatformOrder, *, gateway_payment_id: str, actor_id: uuid.UUID | None
    ) -> PlatformPayment:
        """Everything a paid plan order does. The order row must be locked by the caller.

        Shared by the app's verify call and the Razorpay webhook so both paths grant the
        same subscription, consume the same discounts and settle the same wallet hold.
        """
        payment = await self._repo.mark_order_paid(
            order,
            gateway_payment_id=gateway_payment_id,
            user_message=SUCCESS_USER_MESSAGE,
        )
        plan = await self._repo.get_plan(order.plan_id)
        if plan is None:
            raise AppError('Plan for this order no longer exists', code='billing_plan_invalid')
        await self._repo.upsert_active_subscription(
            user_id=order.user_id,
            plan=plan,
            renewal_mode=order.renewal_mode,
        )
        await self._apply_entitlements(order.user_id, plan)
        user_disc = await self._repo.active_user_discount(order.user_id)
        if user_disc:
            user_disc.consumed_at = datetime.now(UTC)
            user_disc.consumed_order_id = order.id
        if order.coupon_id:
            coupon = await self._db.get(PlatformCoupon, order.coupon_id, with_for_update=True)
            if coupon:
                coupon.redemption_count += 1
        await self._wallet.on_order_paid(order)
        await self._audit(
            actor_id,
            'billing.payment.captured',
            target_type='platform_payment',
            target_id=str(payment.id),
            details={
                'order_id': str(order.id),
                'amount_paise': payment.amount_paise,
                'wallet_paise': order.wallet_paise,
            },
        )
        return payment

    async def _apply_entitlements(self, user_id: uuid.UUID, plan: PlatformPlan) -> None:
        mitra = bool(plan.features.get('mitra_purchased', True))
        row = await self._db.execute(select(UserProfile).where(UserProfile.user_id == user_id))
        profile = row.scalar_one_or_none()
        if profile:
            profile.mitra_purchased = mitra

    async def _refresh_profile_cache(self, user: CurrentUserData) -> None:
        if user.session_id is None:
            return
        from app.core.store import write_profile_cache
        from app.core.user_snapshot import profile_snapshot

        row = await self._db.execute(
            select(User)
            .options(selectinload(User.profile), selectinload(User.role).selectinload(Role.permissions))
            .where(User.id == user.user_id)
        )
        found = row.scalar_one_or_none()
        if found is not None:
            await write_profile_cache(
                session_id=str(user.session_id),
                profile=profile_snapshot(found),
            )

    async def get_subscription(self, user: CurrentUserData) -> SubscriptionResponse | None:
        sub = await self._repo.get_subscription_for_user(user.user_id)
        if sub is None:
            return None
        if (
            sub.status in (SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIALING)
            and sub.current_period_end is not None
            and sub.current_period_end < datetime.now(UTC)
        ):
            # Same rule as the daily job, so the app never shows a lapsed plan as active.
            await expire_subscriptions(self._db, self._settings, user_id=user.user_id)
            await self._db.refresh(sub)
        out = SubscriptionResponse.model_validate(sub)
        out.farm_limit = await owner_farm_limit(self._db, user.user_id)
        out.farms_used = await count_owner_farms(self._db, user.user_id)
        return out

    @staticmethod
    def _plan_features(features: dict, farm_limit: int | None, discount_percent: int) -> dict:
        # These two keys only ever come from the validated fields.
        out = {k: v for k, v in features.items() if k not in ('farm_limit', 'discount_percent')}
        if farm_limit:
            out['farm_limit'] = farm_limit
        if discount_percent:
            out['discount_percent'] = discount_percent
        return out

    async def record_lead(
        self, user: CurrentUserData, event_type: LeadEventType, plan_id: uuid.UUID | None
    ) -> None:
        self._db.add(
            PlatformCheckoutLead(
                user_id=user.user_id,
                event_type=event_type,
                plan_id=plan_id,
                detail_message=event_type.value.replace('_', ' ').title(),
            )
        )
        await self._db.commit()

    async def list_subscribers(self, *, limit: int, offset: int) -> SubscriberListResponse:
        rows, total = await self._repo.list_subscribers(limit=limit, offset=offset)
        items: list[SubscriberListItem] = []
        for sub, usr, plan, pay in rows:
            label, detail = order_status_label(OrderStatus.PAID, SUCCESS_USER_MESSAGE)
            if pay:
                label, detail = payment_status_label(pay.status, pay.user_message)
            items.append(
                SubscriberListItem(
                    user_id=sub.user_id,
                    email=usr.email,
                    plan_name=plan.name,
                    status=sub.status,
                    status_label=label,
                    detail_message=detail,
                    subscribed_at=sub.current_period_start,
                    amount_paise=pay.amount_paise if pay else None,
                )
            )
        return SubscriberListResponse(items=items, total=total, limit=limit, offset=offset)

    async def list_leads(self, *, limit: int, offset: int) -> LeadListResponse:
        rows, total = await self._repo.list_leads(limit=limit, offset=offset)
        items = [
            LeadListItem(
                id=lead.id,
                user_id=lead.user_id,
                email=usr.email,
                event_type=lead.event_type,
                plan_name=plan.name if plan else None,
                detail_message=lead.detail_message,
                created_at=lead.created_at,
            )
            for lead, usr, plan in rows
        ]
        return LeadListResponse(items=items, total=total, limit=limit, offset=offset)

    async def list_payments_admin(self, *, limit: int, offset: int) -> PaymentListResponse:
        rows, total = await self._repo.list_payments_admin(limit=limit, offset=offset)
        items: list[PaymentListItem] = []
        for pay, usr, _order, plan in rows:
            label, detail = payment_status_label(pay.status, pay.user_message)
            items.append(
                PaymentListItem(
                    id=pay.id,
                    user_id=pay.user_id,
                    order_id=pay.order_id,
                    status=pay.status,
                    amount_paise=pay.amount_paise,
                    user_email=usr.email,
                    plan_name=plan.name if plan else None,
                    created_at=pay.created_at,
                    status_label=label,
                    detail_message=detail,
                )
            )
        return PaymentListResponse(items=items, total=total, limit=limit, offset=offset)

    async def create_plan(self, actor: CurrentUserData, payload: PlanCreateRequest) -> PlanAdminResponse:
        version = await self._repo.latest_plan_version(payload.code) + 1
        row = PlatformPlan(
            code=payload.code,
            version=version,
            name=payload.name,
            description=payload.description,
            price_paise=payload.price_paise,
            interval=payload.interval.value,
            trial_days=payload.trial_days,
            features=self._plan_features(payload.features, payload.farm_limit, payload.discount_percent),
            gateway_plan_id=payload.gateway_plan_id,
            is_active=payload.is_active,
        )
        self._db.add(row)
        await self._audit(
            actor.user_id,
            'billing.plan.created',
            target_type='platform_plan',
            target_id=str(row.id),
            details={'code': row.code, 'version': row.version},
        )
        await self._db.commit()
        await self._db.refresh(row)
        return PlanAdminResponse.model_validate(row)

    async def update_plan(
        self, actor: CurrentUserData, plan_id: uuid.UUID, payload: PlanUpdateRequest
    ) -> PlanAdminResponse:
        row = await self._repo.get_plan(plan_id)
        if row is None or row.deleted_at is not None:
            raise NotFoundError('Plan not found', code='billing_plan_not_found')
        limit = plan_farm_limit(row.features)
        discount = plan_discount_percent(row.features)
        if 'farm_limit' in payload.model_fields_set and payload.farm_limit != limit:
            # Subscribers paid for a number of farms; do not change it under them.
            if await self._repo.plan_has_subscribers(row.id):
                raise ConflictError(
                    'This plan has subscribers. Create a new plan to change the number of farms.',
                    code='billing_plan_in_use',
                )
            limit = payload.farm_limit
        if payload.discount_percent is not None:
            discount = payload.discount_percent
        features = payload.features if payload.features is not None else row.features
        row.features = self._plan_features(features, limit, discount)
        for field in (
            'name',
            'description',
            'price_paise',
            'trial_days',
            'gateway_plan_id',
            'is_active',
        ):
            value = getattr(payload, field)
            if value is not None:
                setattr(row, field, value)
        await self._audit(
            actor.user_id,
            'billing.plan.updated',
            target_type='platform_plan',
            target_id=str(row.id),
        )
        await self._db.commit()
        await self._db.refresh(row)
        return PlanAdminResponse.model_validate(row)

    async def list_admin_plans(self, *, limit: int, offset: int) -> list[PlanAdminResponse]:
        rows, _ = await self._repo.list_admin_plans(limit=limit, offset=offset)
        return [PlanAdminResponse.model_validate(r) for r in rows]

    async def create_coupon(self, actor: CurrentUserData, payload: CouponCreateRequest) -> dict:
        if payload.percent_off is None and payload.amount_off_paise is None:
            raise AppError('Coupon needs percent_off or amount_off_paise', code='billing_coupon_invalid')
        row = PlatformCoupon(
            code=payload.code,
            percent_off=payload.percent_off,
            amount_off_paise=payload.amount_off_paise,
            max_redemptions=payload.max_redemptions,
            valid_until=payload.valid_until,
            is_active=payload.is_active,
            created_by_id=actor.user_id,
        )
        self._db.add(row)
        await self._db.commit()
        return {'id': str(row.id), 'code': row.code}

    async def assign_checkout_discount(
        self, actor: CurrentUserData, user_id: uuid.UUID, payload: UserCheckoutDiscountRequest
    ) -> dict:
        row = PlatformUserCheckoutDiscount(
            user_id=user_id,
            percent_off=payload.percent_off,
            valid_until=payload.valid_until,
            reason=payload.reason,
            created_by_id=actor.user_id,
        )
        self._db.add(row)
        await self._audit(
            actor.user_id,
            'billing.discount.assigned',
            target_type='user',
            target_id=str(user_id),
            details={'percent_off': payload.percent_off},
        )
        await self._db.commit()
        return {'id': str(row.id)}

    async def request_refund(self, actor: CurrentUserData, payload: RefundRequestCreate) -> RefundRequestItem:
        payment = await self._repo.get_payment(payload.payment_id)
        if payment is None:
            raise NotFoundError('Payment not found', code='billing_payment_not_found')
        if payment.status != PaymentStatus.CAPTURED:
            raise AppError('Only captured payments can be refunded', code='billing_refund_invalid')
        window = timedelta(days=self._settings.billing_refund_window_days)
        if payment.created_at + window < datetime.now(UTC):
            raise AppError('Refund window has passed', code='billing_refund_window_expired')
        if payload.amount_paise > payment.amount_paise:
            raise AppError('Refund amount exceeds payment', code='billing_refund_invalid')
        pending = await self._repo.pending_refund_for_payment(payment.id)
        if pending:
            raise ConflictError('A refund request is already open', code='billing_refund_pending')
        row = PlatformRefundRequest(
            payment_id=payment.id,
            requested_by_id=actor.user_id,
            amount_paise=payload.amount_paise,
            reason=payload.reason,
            status=RefundRequestStatus.PENDING,
        )
        self._db.add(row)
        await self._audit(
            actor.user_id,
            'billing.refund.requested',
            target_type='platform_refund_request',
            target_id=str(row.id),
            details={'payment_id': str(payment.id), 'amount_paise': payload.amount_paise},
        )
        await self._db.commit()
        await self._db.refresh(row)
        return RefundRequestItem.model_validate(row)

    async def approve_refund(
        self,
        actor: CurrentUserData,
        request_id: uuid.UUID,
        payload: RefundApproveRequest,
    ) -> RefundRequestItem:
        row = await self._db.get(PlatformRefundRequest, request_id)
        if row is None:
            raise NotFoundError('Refund request not found', code='billing_refund_not_found')
        if row.status != RefundRequestStatus.PENDING:
            raise ConflictError('Refund request is not pending', code='billing_refund_invalid')
        if row.requested_by_id == actor.user_id:
            allow_self = actor.role == 'super_admin' or (
                actor.role == 'admin' and self._settings.billing_allow_admin_self_approve
            )
            if allow_self:
                pass
            else:
                raise ForbiddenError('Cannot approve your own refund request')
        valid_until = datetime.now(UTC) + timedelta(minutes=self._settings.billing_refund_execute_minutes)
        row.status = RefundRequestStatus.APPROVED
        row.approved_by_id = actor.user_id
        row.approved_at = datetime.now(UTC)
        row.assigned_executor_id = payload.assigned_executor_id
        row.approval_valid_until = valid_until
        row.approval_note = payload.approval_note
        await self._audit(
            actor.user_id,
            'billing.refund.approved',
            target_type='platform_refund_request',
            target_id=str(row.id),
            details={
                'executor_id': str(payload.assigned_executor_id),
                'approval_valid_until': valid_until.isoformat(),
            },
        )
        await self._db.commit()
        await self._db.refresh(row)
        return RefundRequestItem.model_validate(row)

    async def reject_refund(
        self, actor: CurrentUserData, request_id: uuid.UUID, payload: RefundRejectRequest
    ) -> RefundRequestItem:
        row = await self._db.get(PlatformRefundRequest, request_id)
        if row is None:
            raise NotFoundError('Refund request not found', code='billing_refund_not_found')
        if row.status != RefundRequestStatus.PENDING:
            raise ConflictError('Refund request is not pending', code='billing_refund_invalid')
        row.status = RefundRequestStatus.REJECTED
        row.rejected_by_id = actor.user_id
        row.rejection_reason = payload.rejection_reason
        await self._audit(
            actor.user_id,
            'billing.refund.rejected',
            target_type='platform_refund_request',
            target_id=str(row.id),
        )
        await self._db.commit()
        await self._db.refresh(row)
        return RefundRequestItem.model_validate(row)

    async def execute_refund(self, actor: CurrentUserData, request_id: uuid.UUID) -> dict:
        # Locked: the Celery retry and a second click must not refund the same request twice.
        row = await self._db.get(PlatformRefundRequest, request_id, with_for_update=True)
        if row is None:
            raise NotFoundError('Refund request not found', code='billing_refund_not_found')
        if row.status == RefundRequestStatus.EXECUTED:
            return {'status': 'already_refunded', 'request_id': str(row.id)}
        if row.status != RefundRequestStatus.APPROVED:
            raise AppError('Refund is not approved', code='billing_refund_invalid')
        now = datetime.now(UTC)
        if row.approval_valid_until and row.approval_valid_until < now:
            row.status = RefundRequestStatus.EXPIRED
            await self._db.commit()
            raise AppError('Approval window expired — raise a new request', code='billing_refund_expired')
        if actor.role not in ('super_admin',) and row.assigned_executor_id != actor.user_id:
            raise ForbiddenError('Only the assigned executor may process this refund')
        payment = await self._repo.get_payment(row.payment_id)
        if payment is None or payment.gateway_payment_id is None:
            raise AppError('Payment missing gateway id', code='billing_refund_invalid')
        gw = self._provider.refund_payment(
            payment_id=payment.gateway_payment_id,
            amount_paise=row.amount_paise,
        )
        refund = await self._repo.create_refund_record(
            payment=payment,
            request=row,
            executor_id=actor.user_id,
            gateway_refund_id=gw.gateway_refund_id,
            amount_paise=row.amount_paise,
        )
        payment.user_message = 'Amount was refunded'
        order = await self._repo.get_order(payment.order_id)
        if order is not None:
            await self._wallet.on_payment_refunded(
                order, refunded_paise=row.amount_paise, paid_paise=payment.amount_paise
            )
        await self._audit(
            actor.user_id,
            'billing.refund.executed',
            target_type='platform_refund',
            target_id=str(refund.id),
            details={'request_id': str(row.id), 'amount_paise': row.amount_paise},
        )
        await self._db.commit()
        log.info('billing_refund_executed', request_id=str(row.id), refund_id=str(refund.id))
        return {'status': 'refunded', 'refund_id': str(refund.id)}

    async def list_refund_requests(self, *, limit: int, offset: int) -> list[RefundRequestItem]:
        rows, _ = await self._repo.list_refund_requests(limit=limit, offset=offset)
        return [RefundRequestItem.model_validate(r) for r in rows]

    async def get_setting(self, key: str) -> dict | None:
        row = await self._db.execute(select(PlatformBillingSetting).where(PlatformBillingSetting.key == key))
        found = row.scalar_one_or_none()
        return found.value if found else None

    async def upsert_setting(self, actor: CurrentUserData, key: str, value: dict) -> dict:
        if key == REFERRAL_SETTINGS_KEY:
            # Same rules as PUT /wallet/admin/settings; never store an unchecked programme.
            from pydantic import ValidationError

            try:
                value = ReferralSettings.model_validate(value).model_dump()
            except ValidationError as exc:
                raise AppError(
                    'Refer & Earn settings are not valid',
                    code='billing_setting_invalid',
                    details=exc.errors(include_url=False, include_context=False, include_input=False),
                ) from None
        row = await self._db.execute(select(PlatformBillingSetting).where(PlatformBillingSetting.key == key))
        found = row.scalar_one_or_none()
        if found is None:
            found = PlatformBillingSetting(key=key, value=value)
            self._db.add(found)
        else:
            found.value = value
        await self._audit(
            actor.user_id,
            'billing.settings.updated',
            target_type='platform_billing_setting',
            target_id=key,
        )
        await self._db.commit()
        return found.value

    async def ingest_webhook(self, event_id: str, payload: dict) -> bool:
        existing = await self._repo.get_webhook_by_event_id(event_id)
        if existing:
            return False
        await self._repo.store_webhook(event_id=event_id, payload=payload)
        await self._db.commit()
        return True

    async def process_webhook_payload(self, event_id: str, payload: dict) -> None:
        stored = await self._repo.get_webhook_by_event_id(event_id)
        if stored is None:
            stored = await self._repo.store_webhook(event_id=event_id, payload=payload)
        if stored.status == 'processed':
            return
        try:
            entity = payload.get('payload', {}).get('payment', {}).get('entity', {})
            if not entity:
                entity = payload.get('payload', {}).get('order', {}).get('entity', {})
            gateway_payment_id = entity.get('id')
            gateway_order_id = entity.get('order_id')
            amount = int(entity.get('amount', 0))
            if gateway_order_id and gateway_payment_id:
                row = await self._db.execute(
                    select(PlatformOrder)
                    .where(PlatformOrder.gateway_order_id == gateway_order_id)
                    .with_for_update()
                )
                order = row.scalar_one_or_none()
                if order is not None:
                    # Razorpay can capture after our checkout window closed: the money is
                    # taken, so an expired (never failed) order is still honoured.
                    payable = order.status in (OrderStatus.PENDING, OrderStatus.EXPIRED)
                    if payable and amount == order.total_paise:
                        order.status = OrderStatus.PENDING
                        await self._capture_order(order, gateway_payment_id=gateway_payment_id, actor_id=None)
                    elif order.status != OrderStatus.PAID:
                        log.warning(
                            'billing_webhook_order_mismatch',
                            order_id=str(order.id),
                            status=order.status,
                            amount=amount,
                            expected=order.total_paise,
                        )
                else:
                    # Same Razorpay webhook endpoint also confirms marketplace checkouts.
                    from app.modules.marketplace.service import MarketplaceService

                    market = MarketplaceService(self._db, self._settings)
                    await market.capture_payment_from_webhook(
                        gateway_order_id=gateway_order_id,
                        gateway_payment_id=gateway_payment_id,
                        payment_method=entity.get('method'),
                    )
            stored.status = 'processed'
            stored.processed_at = datetime.now(UTC)
        except Exception as exc:
            # Drop half-applied capture work, then record the failure on a clean session.
            await self._db.rollback()
            stored = await self._repo.get_webhook_by_event_id(event_id) or await self._repo.store_webhook(
                event_id=event_id, payload=payload
            )
            stored.status = 'failed'
            stored.error_message = str(exc)
            log.warning('billing_webhook_failed', event_id=event_id, error=str(exc))
        await self._db.commit()
