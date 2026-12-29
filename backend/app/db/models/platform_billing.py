from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class PlatformPlan(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'platform_plans'

    code: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default='1')
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    price_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    interval: Mapped[str] = mapped_column(String(16), nullable=False)  # month | year
    trial_days: Mapped[int] = mapped_column(Integer, nullable=False, server_default='0')
    features: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default='{}')
    gateway_plan_id: Mapped[str | None] = mapped_column(String(120))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default='true')
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint('code', 'version', name='uq_platform_plans_code_version'),
        CheckConstraint("interval IN ('month','year')", name='ck_platform_plans_interval'),
        CheckConstraint('price_paise >= 0', name='ck_platform_plans_price'),
    )


class PlatformCoupon(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'platform_coupons'

    code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    percent_off: Mapped[int | None] = mapped_column(Integer)
    amount_off_paise: Mapped[int | None] = mapped_column(Integer)
    max_redemptions: Mapped[int | None] = mapped_column(Integer)
    redemption_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default='0')
    valid_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default='true')
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey('users.id', ondelete='SET NULL'))


class PlatformSubscription(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'platform_subscriptions'

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True
    )
    plan_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('platform_plans.id', ondelete='RESTRICT'), nullable=False
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    renewal_mode: Mapped[str] = mapped_column(String(16), nullable=False, server_default='manual')
    current_period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_at_period_end: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default='false')
    gateway_subscription_id: Mapped[str | None] = mapped_column(String(120))
    mandate_status: Mapped[str | None] = mapped_column(String(32))

    __table_args__ = (
        Index('ix_platform_subscriptions_period_end', 'current_period_end'),
        UniqueConstraint('gateway_subscription_id', name='uq_platform_subscriptions_gateway'),
    )


class PlatformOrder(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'platform_orders'

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True
    )
    plan_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey('platform_plans.id', ondelete='RESTRICT'))
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    subtotal_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    discount_paise: Mapped[int] = mapped_column(Integer, nullable=False, server_default='0')
    # Paid from the user's wallet; already taken off total_paise (what the gateway charges).
    wallet_paise: Mapped[int] = mapped_column(Integer, nullable=False, server_default='0')
    tax_paise: Mapped[int] = mapped_column(Integer, nullable=False, server_default='0')
    total_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    wallet_paise: Mapped[int] = mapped_column(Integer, nullable=False, server_default='0')
    currency: Mapped[str] = mapped_column(String(3), nullable=False, server_default='INR')
    renewal_mode: Mapped[str] = mapped_column(String(16), nullable=False, server_default='manual')
    coupon_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey('platform_coupons.id'))
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    gateway_order_id: Mapped[str | None] = mapped_column(String(120))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_code: Mapped[str | None] = mapped_column(String(64))
    user_message: Mapped[str | None] = mapped_column(String(255))

    __table_args__ = (
        UniqueConstraint('idempotency_key', name='uq_platform_orders_idempotency'),
        Index('ix_platform_orders_user_status', 'user_id', 'status'),
    )


class PlatformPayment(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'platform_payments'

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('platform_orders.id', ondelete='CASCADE'), nullable=False
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    amount_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    gateway_payment_id: Mapped[str | None] = mapped_column(String(120))
    failure_code: Mapped[str | None] = mapped_column(String(64))
    user_message: Mapped[str] = mapped_column(String(255), nullable=False)
    gateway_error_raw: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (UniqueConstraint('gateway_payment_id', name='uq_platform_payments_gateway'),)


class PlatformRefundRequest(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'platform_refund_requests'

    payment_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('platform_payments.id', ondelete='CASCADE'), nullable=False, index=True
    )
    requested_by_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey('users.id', ondelete='SET NULL'))
    amount_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    approved_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='SET NULL')
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    assigned_executor_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='SET NULL')
    )
    approval_valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approval_note: Mapped[str | None] = mapped_column(Text)
    rejected_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='SET NULL')
    )
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    executed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='SET NULL')
    )
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PlatformRefund(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'platform_refunds'

    payment_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('platform_payments.id', ondelete='CASCADE'), nullable=False
    )
    refund_request_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('platform_refund_requests.id', ondelete='CASCADE'), nullable=False
    )
    amount_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    gateway_refund_id: Mapped[str | None] = mapped_column(String(120))
    executed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='SET NULL')
    )

    __table_args__ = (UniqueConstraint('gateway_refund_id', name='uq_platform_refunds_gateway'),)


class PlatformWebhookEvent(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'platform_webhook_events'

    event_id: Mapped[str] = mapped_column(String(120), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, server_default='razorpay')
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default='pending')
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_message: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (UniqueConstraint('event_id', name='uq_platform_webhook_events_event'),)


class PlatformUserCheckoutDiscount(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'platform_user_checkout_discounts'

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True
    )
    percent_off: Mapped[int] = mapped_column(Integer, nullable=False, server_default='0')
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey('users.id', ondelete='SET NULL'))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consumed_order_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey('platform_orders.id'))


class PlatformCheckoutLead(Base, UUIDPrimaryKeyMixin):
    __tablename__ = 'platform_checkout_leads'

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    plan_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey('platform_plans.id'))
    order_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey('platform_orders.id'))
    detail_message: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PlatformBillingSetting(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'platform_billing_settings'

    key: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    value: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default='{}')


class PlatformInvoice(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'platform_invoices'

    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey('users.id', ondelete='CASCADE'), index=True)
    payment_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('platform_payments.id', ondelete='CASCADE')
    )
    invoice_number: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    taxable_value_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    gst_rate_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, server_default='0')
    pdf_path: Mapped[str | None] = mapped_column(String(500))
