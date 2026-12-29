from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.db.models.platform_billing import (
    PlatformCheckoutLead,
    PlatformCoupon,
    PlatformOrder,
    PlatformPayment,
    PlatformPlan,
    PlatformRefund,
    PlatformRefundRequest,
    PlatformSubscription,
    PlatformUserCheckoutDiscount,
    PlatformWebhookEvent,
)
from app.db.models.users import User
from app.modules.platform_billing.constants import (
    OrderStatus,
    PaymentStatus,
    RefundRequestStatus,
    SubscriptionStatus,
)


class PlatformBillingRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def list_active_plans(self) -> list[PlatformPlan]:
        rows = await self._db.execute(
            select(PlatformPlan)
            .where(PlatformPlan.is_active.is_(True), PlatformPlan.deleted_at.is_(None))
            .order_by(PlatformPlan.price_paise)
        )
        return list(rows.scalars().all())

    async def get_plan(self, plan_id: uuid.UUID) -> PlatformPlan | None:
        return await self._db.get(PlatformPlan, plan_id)

    async def latest_plan_version(self, code: str) -> int:
        value = await self._db.scalar(
            select(func.max(PlatformPlan.version)).where(PlatformPlan.code == code)
        )
        return int(value or 0)

    async def plan_has_subscribers(self, plan_id: uuid.UUID) -> bool:
        found = await self._db.scalar(
            select(PlatformSubscription.id).where(PlatformSubscription.plan_id == plan_id).limit(1)
        )
        return found is not None

    async def list_admin_plans(self, *, limit: int, offset: int) -> tuple[list[PlatformPlan], int]:
        base = select(PlatformPlan).where(PlatformPlan.deleted_at.is_(None)).order_by(PlatformPlan.code)
        total = await self._db.scalar(select(func.count()).select_from(base.subquery()))
        rows = await self._db.execute(base.limit(limit).offset(offset))
        return list(rows.scalars().all()), int(total or 0)

    async def get_coupon(self, code: str) -> PlatformCoupon | None:
        row = await self._db.execute(select(PlatformCoupon).where(PlatformCoupon.code == code.upper()))
        return row.scalar_one_or_none()

    async def active_user_discount(self, user_id: uuid.UUID) -> PlatformUserCheckoutDiscount | None:
        now = datetime.now(UTC)
        row = await self._db.execute(
            select(PlatformUserCheckoutDiscount)
            .where(
                PlatformUserCheckoutDiscount.user_id == user_id,
                PlatformUserCheckoutDiscount.consumed_at.is_(None),
                PlatformUserCheckoutDiscount.percent_off > 0,
            )
            .order_by(PlatformUserCheckoutDiscount.created_at.desc())
            .limit(1)
        )
        disc = row.scalar_one_or_none()
        if disc and disc.valid_until and disc.valid_until < now:
            return None
        return disc

    async def get_order_by_idempotency(self, key: str) -> PlatformOrder | None:
        row = await self._db.execute(select(PlatformOrder).where(PlatformOrder.idempotency_key == key))
        return row.scalar_one_or_none()

    async def get_order(self, order_id: uuid.UUID) -> PlatformOrder | None:
        return await self._db.get(PlatformOrder, order_id)

    async def get_order_for_update(self, order_id: uuid.UUID) -> PlatformOrder | None:
        row = await self._db.execute(
            select(PlatformOrder)
            .where(PlatformOrder.id == order_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return row.scalar_one_or_none()

    async def get_payment(self, payment_id: uuid.UUID) -> PlatformPayment | None:
        return await self._db.get(PlatformPayment, payment_id)

    async def get_subscription_for_user(self, user_id: uuid.UUID) -> PlatformSubscription | None:
        row = await self._db.execute(
            select(PlatformSubscription)
            .where(PlatformSubscription.user_id == user_id)
            .order_by(PlatformSubscription.created_at.desc())
            .limit(1)
        )
        return row.scalar_one_or_none()

    async def list_payments_admin(
        self, *, limit: int, offset: int
    ) -> tuple[list[tuple[PlatformPayment, User, PlatformOrder, PlatformPlan | None]], int]:
        stmt = (
            select(PlatformPayment, User, PlatformOrder, PlatformPlan)
            .join(User, User.id == PlatformPayment.user_id)
            .join(PlatformOrder, PlatformOrder.id == PlatformPayment.order_id)
            .join(PlatformPlan, PlatformPlan.id == PlatformOrder.plan_id, isouter=True)
            .order_by(PlatformPayment.created_at.desc())
        )
        count = await self._db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = await self._db.execute(stmt.limit(limit).offset(offset))
        return list(rows.all()), int(count or 0)

    async def list_subscribers(
        self, *, limit: int, offset: int
    ) -> tuple[list[tuple[PlatformSubscription, User, PlatformPlan, PlatformPayment | None]], int]:
        pay = aliased(PlatformPayment)
        stmt = (
            select(PlatformSubscription, User, PlatformPlan, pay)
            .join(User, User.id == PlatformSubscription.user_id)
            .join(PlatformPlan, PlatformPlan.id == PlatformSubscription.plan_id)
            .outerjoin(
                pay,
                (pay.user_id == PlatformSubscription.user_id) & (pay.status == PaymentStatus.CAPTURED),
            )
            .where(PlatformSubscription.status.in_([SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIALING]))
            .order_by(PlatformSubscription.created_at.desc())
        )
        count = await self._db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = await self._db.execute(stmt.limit(limit).offset(offset))
        return list(rows.all()), int(count or 0)

    async def list_leads(
        self, *, limit: int, offset: int
    ) -> tuple[list[tuple[PlatformCheckoutLead, User, PlatformPlan | None]], int]:
        stmt = (
            select(PlatformCheckoutLead, User, PlatformPlan)
            .join(User, User.id == PlatformCheckoutLead.user_id)
            .join(PlatformPlan, PlatformPlan.id == PlatformCheckoutLead.plan_id, isouter=True)
            .order_by(PlatformCheckoutLead.created_at.desc())
        )
        count = await self._db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = await self._db.execute(stmt.limit(limit).offset(offset))
        return list(rows.all()), int(count or 0)

    async def list_refund_requests(
        self, *, limit: int, offset: int, status: str | None = None
    ) -> tuple[list[PlatformRefundRequest], int]:
        stmt = select(PlatformRefundRequest).order_by(PlatformRefundRequest.created_at.desc())
        if status:
            stmt = stmt.where(PlatformRefundRequest.status == status)
        count = await self._db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = await self._db.execute(stmt.limit(limit).offset(offset))
        return list(rows.scalars().all()), int(count or 0)

    async def pending_refund_for_payment(self, payment_id: uuid.UUID) -> PlatformRefundRequest | None:
        row = await self._db.execute(
            select(PlatformRefundRequest).where(
                PlatformRefundRequest.payment_id == payment_id,
                PlatformRefundRequest.status.in_(
                    [RefundRequestStatus.PENDING, RefundRequestStatus.APPROVED]
                ),
            )
        )
        return row.scalar_one_or_none()

    async def store_webhook(self, *, event_id: str, payload: dict) -> PlatformWebhookEvent:
        row = PlatformWebhookEvent(event_id=event_id, payload=payload, status='pending')
        self._db.add(row)
        await self._db.flush()
        return row

    async def get_webhook_by_event_id(self, event_id: str) -> PlatformWebhookEvent | None:
        row = await self._db.execute(
            select(PlatformWebhookEvent).where(PlatformWebhookEvent.event_id == event_id)
        )
        return row.scalar_one_or_none()

    async def subscription_period_end(self, interval: str, *, start: datetime | None = None) -> datetime:
        base = start or datetime.now(UTC)
        if interval == 'year':
            return base + timedelta(days=365)
        return base + timedelta(days=30)

    async def mark_order_paid(
        self,
        order: PlatformOrder,
        *,
        gateway_payment_id: str,
        user_message: str,
    ) -> PlatformPayment:
        order.status = OrderStatus.PAID
        payment = PlatformPayment(
            user_id=order.user_id,
            order_id=order.id,
            status=PaymentStatus.CAPTURED,
            amount_paise=order.total_paise,
            gateway_payment_id=gateway_payment_id,
            user_message=user_message,
        )
        self._db.add(payment)
        await self._db.flush()
        return payment

    async def upsert_active_subscription(
        self,
        *,
        user_id: uuid.UUID,
        plan: PlatformPlan,
        renewal_mode: str,
    ) -> PlatformSubscription:
        sub = await self.get_subscription_for_user(user_id)
        now = datetime.now(UTC)
        start = now
        extend_from = now
        if (
            sub is not None
            and sub.status in (SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIALING)
            and sub.current_period_end is not None
            and sub.current_period_end > now
        ):
            # Paying early adds to the days left instead of throwing them away.
            start = sub.current_period_start or now
            extend_from = sub.current_period_end
        end = await self.subscription_period_end(plan.interval, start=extend_from)
        if sub is None:
            sub = PlatformSubscription(
                user_id=user_id,
                plan_id=plan.id,
                status=SubscriptionStatus.ACTIVE if plan.trial_days == 0 else SubscriptionStatus.TRIALING,
                renewal_mode=renewal_mode,
                current_period_start=start,
                current_period_end=end,
            )
            self._db.add(sub)
        else:
            sub.plan_id = plan.id
            sub.status = SubscriptionStatus.ACTIVE
            sub.renewal_mode = renewal_mode
            sub.current_period_start = start
            sub.current_period_end = end
            sub.cancel_at_period_end = False
        await self._db.flush()
        return sub

    async def create_refund_record(
        self,
        *,
        payment: PlatformPayment,
        request: PlatformRefundRequest,
        executor_id: uuid.UUID,
        gateway_refund_id: str,
        amount_paise: int,
    ) -> PlatformRefund:
        payment.status = PaymentStatus.REFUNDED
        request.status = RefundRequestStatus.EXECUTED
        request.executed_by_id = executor_id
        request.executed_at = datetime.now(UTC)
        refund = PlatformRefund(
            payment_id=payment.id,
            refund_request_id=request.id,
            amount_paise=amount_paise,
            status='processed',
            gateway_refund_id=gateway_refund_id,
            executed_by_id=executor_id,
        )
        self._db.add(refund)
        await self._db.flush()
        return refund
