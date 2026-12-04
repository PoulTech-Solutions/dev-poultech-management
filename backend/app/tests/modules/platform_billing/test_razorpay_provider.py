from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import pytest

from app.core.exceptions import AppError
from app.modules.platform_billing.provider import RazorpayProvider


def _settings(**overrides):
    base = {
        'razorpay_mode': 'test',
        'razorpay_key_id': 'rzp_test_key',
        'razorpay_key_secret': 'rzp_test_secret',
        'razorpay_webhook_secret': 'whsec',
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def test_mock_mode_when_mode_is_mock():
    provider = RazorpayProvider(_settings(razorpay_mode='mock'))
    assert provider.mock_mode is True
    order = provider.create_order(amount_paise=10000, receipt='rcpt-1')
    assert order.gateway_order_id.startswith('order_mock_')


def test_mock_mode_when_keys_missing():
    provider = RazorpayProvider(
        _settings(razorpay_mode='test', razorpay_key_id='', razorpay_key_secret='')
    )
    assert provider.mock_mode is True


def test_live_create_order_success():
    provider = RazorpayProvider(_settings())
    response = MagicMock()
    response.status_code = 200
    response.json.return_value = {'id': 'order_live_abc', 'amount': 50000, 'currency': 'INR'}

    client = MagicMock()
    client.post.return_value = response
    client.__enter__.return_value = client
    client.__exit__.return_value = False

    with patch('app.modules.platform_billing.provider.httpx.Client', return_value=client):
        order = provider.create_order(amount_paise=50000, receipt='receipt-1234567890')

    assert order.gateway_order_id == 'order_live_abc'
    assert order.amount_paise == 50000
    kwargs = client.post.call_args.kwargs
    assert kwargs['auth'] == ('rzp_test_key', 'rzp_test_secret')
    assert kwargs['json']['amount'] == 50000
    assert kwargs['json']['payment_capture'] == 1
    assert len(kwargs['json']['receipt']) <= 40


def test_live_create_order_gateway_error():
    provider = RazorpayProvider(_settings())
    response = MagicMock()
    response.status_code = 400
    response.json.return_value = {'error': {'description': 'Amount is invalid', 'code': 'BAD_REQUEST'}}

    client = MagicMock()
    client.post.return_value = response
    client.__enter__.return_value = client
    client.__exit__.return_value = False

    with (
        patch('app.modules.platform_billing.provider.httpx.Client', return_value=client),
        pytest.raises(AppError) as exc,
    ):
        provider.create_order(amount_paise=100, receipt='r1')
    assert exc.value.code == 'payment_gateway_error'


def test_live_create_order_network_error():
    provider = RazorpayProvider(_settings())
    client = MagicMock()
    client.post.side_effect = httpx.ConnectError('boom')
    client.__enter__.return_value = client
    client.__exit__.return_value = False

    with (
        patch('app.modules.platform_billing.provider.httpx.Client', return_value=client),
        pytest.raises(AppError) as exc,
    ):
        provider.create_order(amount_paise=100, receipt='r1')
    assert exc.value.code == 'payment_gateway_error'


def test_live_refund_success():
    provider = RazorpayProvider(_settings())
    response = MagicMock()
    response.status_code = 200
    response.json.return_value = {'id': 'rfnd_live_1', 'amount': 2500}

    client = MagicMock()
    client.post.return_value = response
    client.__enter__.return_value = client
    client.__exit__.return_value = False

    with patch('app.modules.platform_billing.provider.httpx.Client', return_value=client):
        refund = provider.refund_payment(payment_id='pay_live_1', amount_paise=2500)

    assert refund.gateway_refund_id == 'rfnd_live_1'
    assert refund.amount_paise == 2500
    assert '/payments/pay_live_1/refund' in client.post.call_args.args[0]


def test_live_verify_payment_signature():
    provider = RazorpayProvider(_settings(razorpay_key_secret='secret'))
    order_id = 'order_1'
    payment_id = 'pay_1'
    import hashlib
    import hmac

    signature = hmac.new(
        b'secret', f'{order_id}|{payment_id}'.encode(), hashlib.sha256
    ).hexdigest()
    assert provider.verify_payment_signature(
        order_id=order_id, payment_id=payment_id, signature=signature
    )
    assert not provider.verify_payment_signature(
        order_id=order_id, payment_id=payment_id, signature='bad'
    )
