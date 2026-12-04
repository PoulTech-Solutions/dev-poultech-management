from __future__ import annotations

import hashlib
import hmac
import uuid
from dataclasses import dataclass
from typing import Protocol

import httpx
import structlog

from app.core.config import Settings
from app.core.exceptions import AppError

log = structlog.get_logger()

RAZORPAY_API_BASE = 'https://api.razorpay.com/v1'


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
        if self._settings.razorpay_mode == 'mock':
            return True
        return not self._settings.razorpay_key_id or not self._settings.razorpay_key_secret

    def _auth(self) -> tuple[str, str]:
        return (self._settings.razorpay_key_id, self._settings.razorpay_key_secret)

    def _raise_gateway(
        self,
        *,
        action: str,
        response: httpx.Response | None = None,
        exc: Exception | None = None,
    ) -> None:
        detail = None
        status = None
        if response is not None:
            status = response.status_code
            try:
                body = response.json()
                err = body.get('error') if isinstance(body, dict) else None
                if isinstance(err, dict):
                    detail = err.get('description') or err.get('code')
            except Exception:
                detail = None
        log.warning(
            'razorpay_gateway_error',
            action=action,
            status=status,
            detail=detail,
            error=str(exc) if exc else None,
        )
        raise AppError(
            'Payment gateway request failed. Try again shortly.',
            code='payment_gateway_error',
            details=[{'field': 'gateway', 'message': detail or action}],
        )

    def create_order(self, *, amount_paise: int, receipt: str, currency: str = 'INR') -> GatewayOrder:
        if self.mock_mode:
            gid = f'order_mock_{uuid.uuid4().hex[:24]}'
            log.info('billing_mock_order_created', gateway_order_id=gid, amount_paise=amount_paise)
            return GatewayOrder(gateway_order_id=gid, amount_paise=amount_paise, currency=currency)

        payload = {
            'amount': int(amount_paise),
            'currency': currency,
            'receipt': (receipt or uuid.uuid4().hex)[:40],
            'payment_capture': 1,
        }
        try:
            with httpx.Client(timeout=30.0) as client:
                response = client.post(
                    f'{RAZORPAY_API_BASE}/orders',
                    json=payload,
                    auth=self._auth(),
                )
        except httpx.HTTPError as exc:
            self._raise_gateway(action='create_order', exc=exc)
            raise  # pragma: no cover

        if response.status_code >= 400:
            self._raise_gateway(action='create_order', response=response)

        data = response.json()
        order_id = data.get('id')
        if not isinstance(order_id, str) or not order_id:
            self._raise_gateway(action='create_order_invalid_response', response=response)
        log.info(
            'razorpay_order_created',
            gateway_order_id=order_id,
            amount_paise=amount_paise,
            mode=self._settings.razorpay_mode,
        )
        return GatewayOrder(gateway_order_id=order_id, amount_paise=amount_paise, currency=currency)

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

        try:
            with httpx.Client(timeout=30.0) as client:
                response = client.post(
                    f'{RAZORPAY_API_BASE}/payments/{payment_id}/refund',
                    json={'amount': int(amount_paise)},
                    auth=self._auth(),
                )
        except httpx.HTTPError as exc:
            self._raise_gateway(action='refund', exc=exc)
            raise  # pragma: no cover

        if response.status_code >= 400:
            self._raise_gateway(action='refund', response=response)

        data = response.json()
        refund_id = data.get('id')
        if not isinstance(refund_id, str) or not refund_id:
            self._raise_gateway(action='refund_invalid_response', response=response)
        log.info(
            'razorpay_refund_created',
            gateway_refund_id=refund_id,
            gateway_payment_id=payment_id,
            amount_paise=amount_paise,
        )
        return GatewayRefund(gateway_refund_id=refund_id, amount_paise=amount_paise)


def get_payment_provider(settings: Settings) -> PaymentProvider:
    return RazorpayProvider(settings)
