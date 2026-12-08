from __future__ import annotations

from app.modules.platform_billing.constants import FAILURE_USER_MESSAGES, OrderStatus, PaymentStatus


def order_status_label(status: str, user_message: str | None = None) -> tuple[str, str]:
    if status == OrderStatus.PAID:
        return 'Payment successful', user_message or 'Your subscription is active'
    if status == OrderStatus.PENDING:
        return 'Waiting for payment', user_message or 'Complete payment to activate your plan'
    if status == OrderStatus.FAILED:
        return 'Payment failed', user_message or FAILURE_USER_MESSAGES['unknown']
    if status == OrderStatus.EXPIRED:
        return 'Checkout expired', 'This checkout session expired — start again'
    return status, user_message or ''


def payment_status_label(status: str, user_message: str | None) -> tuple[str, str]:
    if status == PaymentStatus.CAPTURED:
        return 'Payment successful', user_message or 'Payment captured'
    if status == PaymentStatus.FAILED:
        return 'Payment failed', user_message or FAILURE_USER_MESSAGES['unknown']
    if status == PaymentStatus.PENDING:
        return 'Payment pending', user_message or 'Awaiting confirmation from the bank'
    if status == PaymentStatus.REFUNDED:
        return 'Refunded', user_message or 'Amount was refunded'
    return status, user_message or ''
