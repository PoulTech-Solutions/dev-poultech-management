from __future__ import annotations

import hashlib
import hmac
import uuid
from dataclasses import dataclass
from typing import Protocol

import structlog

from app.core.config import Settings

log = structlog.get_logger()


@dataclass(frozen=True, slots=True)
class GatewayOrder:
    gateway_order_id: str
    amount_paise: int
    currency: str


@dataclass(frozen=True, slots=True)
class GatewayRefund:
    gateway_refund_id: str
    amount_paise: int


class PaymentProvider(Protocol):
    def create_order(self, *, amount_paise: int, receipt: str, currency: str = 'INR') -> GatewayOrder: ...

    def verify_payment_signature(
        self, *, order_id: str, payment_id: str, signature: str | None
    ) -> bool: ...

    def verify_webhook_signature(self, body: bytes, signature: str | None) -> bool: ...

    def refund_payment(self, *, payment_id: str, amount_paise: int) -> GatewayRefund: ...


class RazorpayProvider:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    @property
    def mock_mode(self) -> bool:
        return self._settings.razorpay_mode == 'mock' or not self._settings.razorpay_key_secret

    def create_order(self, *, amount_paise: int, receipt: str, currency: str = 'INR') -> GatewayOrder:
        _ = receipt
        if self.mock_mode:
            gid = f'order_mock_{uuid.uuid4().hex[:24]}'
            log.info('billing_mock_order_created', gateway_order_id=gid, amount_paise=amount_paise)
            return GatewayOrder(gateway_order_id=gid, amount_paise=amount_paise, currency=currency)
        raise NotImplementedError('Live Razorpay order create is not configured in this build')

    def verify_payment_signature(
        self, *, order_id: str, payment_id: str, signature: str | None
    ) -> bool:
        if self.mock_mode:
            return payment_id.startswith('pay_mock_') or payment_id.startswith('pay_')
        if not signature or not self._settings.razorpay_key_secret:
            return False
        payload = f'{order_id}|{payment_id}'.encode()
        expected = hmac.new(
            self._settings.razorpay_key_secret.encode(),
            payload,
            hashlib.sha256,
        ).hexdigest()
        return hmac.compare_digest(expected, signature)

    def verify_webhook_signature(self, body: bytes, signature: str | None) -> bool:
        if self.mock_mode:
            return True
        secret = self._settings.razorpay_webhook_secret
        if not secret or not signature:
            return False
        expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature)

    def refund_payment(self, *, payment_id: str, amount_paise: int) -> GatewayRefund:
        if self.mock_mode:
            rid = f'rfnd_mock_{uuid.uuid4().hex[:24]}'
            log.info('billing_mock_refund', gateway_payment_id=payment_id, amount_paise=amount_paise)
            return GatewayRefund(gateway_refund_id=rid, amount_paise=amount_paise)
        raise NotImplementedError('Live Razorpay refund is not configured in this build')


def get_payment_provider(settings: Settings) -> PaymentProvider:
    return RazorpayProvider(settings)
