from __future__ import annotations

from enum import StrEnum


class PlanInterval(StrEnum):
    MONTH = 'month'
    YEAR = 'year'


class OrderStatus(StrEnum):
    PENDING = 'pending'
    PAID = 'paid'
    FAILED = 'failed'
    EXPIRED = 'expired'


class PaymentStatus(StrEnum):
    PENDING = 'pending'
    CAPTURED = 'captured'
    FAILED = 'failed'
    REFUNDED = 'refunded'


class SubscriptionStatus(StrEnum):
    TRIALING = 'trialing'
    ACTIVE = 'active'
    PAST_DUE = 'past_due'
    CANCELED = 'canceled'
    EXPIRED = 'expired'


class RefundRequestStatus(StrEnum):
    PENDING = 'pending_approval'
    APPROVED = 'approved_delegated'
    REJECTED = 'rejected'
    EXPIRED = 'expired'
    EXECUTED = 'executed'
    FAILED = 'execution_failed'


class LeadEventType(StrEnum):
    VIEWED_PLANS = 'viewed_plans'
    STARTED_CHECKOUT = 'started_checkout'
    PAYMENT_FAILED = 'payment_failed'
    ABANDONED = 'abandoned'


FAILURE_USER_MESSAGES: dict[str, str] = {
    'payment_cancelled': 'Payment cancelled before completion',
    'payment_timeout': 'Payment timed out — try again',
    'card_declined': 'Card declined by the bank',
    'insufficient_funds': 'Insufficient funds',
    'upi_failed': 'UPI payment failed or was not completed',
    'gateway_error': 'Payment could not be processed — try again later',
    'amount_mismatch': 'Payment amount did not match — contact support',
    'unknown': 'Payment failed — try again or use another method',
}

SUCCESS_USER_MESSAGE = 'Payment successful'
