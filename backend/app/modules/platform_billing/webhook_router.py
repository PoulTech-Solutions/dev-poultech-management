from __future__ import annotations

import json
import uuid
from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, Request

from app.core.config import Settings, get_settings
from app.db.session import DbSession
from app.modules.platform_billing.provider import get_payment_provider
from app.modules.platform_billing.repository import PlatformBillingRepository
from app.modules.platform_billing.service import PlatformBillingService
from app.tasks.billing import process_webhook_event

router = APIRouter(prefix='/webhooks', tags=['webhooks'])
log = structlog.get_logger()


def get_billing_service(
    db: DbSession, settings: Annotated[Settings, Depends(get_settings)]
) -> PlatformBillingService:
    return PlatformBillingService(PlatformBillingRepository(db), settings)


BillingS = Annotated[PlatformBillingService, Depends(get_billing_service)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


@router.post('/razorpay')
async def razorpay_webhook(request: Request, billing: BillingS, settings: SettingsDep) -> dict:
    body = await request.body()
    signature = request.headers.get('x-razorpay-signature')
    provider = get_payment_provider(settings)
    if not provider.verify_webhook_signature(body, signature):
        log.warning('billing_webhook_bad_signature')
        return {'status': 'ignored'}
    payload = json.loads(body)
    event_id = str(payload.get('event', uuid.uuid4().hex))
    if not payload.get('event'):
        payload['event'] = event_id
    created = await billing.ingest_webhook(event_id, payload)
    if created:
        process_webhook_event.delay(event_id)
    return {'status': 'accepted'}
