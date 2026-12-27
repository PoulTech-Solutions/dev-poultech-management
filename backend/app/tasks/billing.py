from __future__ import annotations

import asyncio
import concurrent.futures
from collections.abc import Coroutine
from typing import Any

import structlog
from celery import Task

from app.core.celery_app import celery_app
from app.core.config import get_settings

log = structlog.get_logger()


def _run_async[T](coro: Coroutine[Any, Any, T]) -> T:
    """Run async billing work from Celery (eager mode runs inside pytest's event loop)."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


@celery_app.task(
    name='app.tasks.billing.process_webhook_event',
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={'max_retries': 2},
)
def process_webhook_event(_self: Task, event_id: str) -> dict:
    settings = get_settings()

    async def _run() -> None:
        from sqlalchemy import select

        from app.db.models.platform_billing import PlatformWebhookEvent
        from app.db.session import SessionLocal
        from app.modules.platform_billing.provider import get_payment_provider
        from app.modules.platform_billing.repository import PlatformBillingRepository
        from app.modules.platform_billing.service import PlatformBillingService

        async with SessionLocal() as db:
            row = await db.execute(
                select(PlatformWebhookEvent).where(PlatformWebhookEvent.event_id == event_id)
            )
            stored = row.scalar_one_or_none()
            if stored is None:
                return
            provider = get_payment_provider(settings)
            service = PlatformBillingService(PlatformBillingRepository(db), settings, provider)
            await service.process_webhook_payload(event_id, stored.payload)

    _run_async(_run())
    log.info('billing_webhook_processed', event_id=event_id)
    return {'status': 'ok', 'event_id': event_id}


@celery_app.task(
    name='app.tasks.billing.execute_refund',
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={'max_retries': 2},
)
def execute_refund(_self: Task, request_id: str, actor_id: str) -> dict:
    import uuid

    settings = get_settings()

    async def _run() -> dict:
        from app.core.deps import CurrentUserData
        from app.db.session import SessionLocal
        from app.modules.platform_billing.provider import get_payment_provider
        from app.modules.platform_billing.repository import PlatformBillingRepository
        from app.modules.platform_billing.service import PlatformBillingService

        async with SessionLocal() as db:
            provider = get_payment_provider(settings)
            service = PlatformBillingService(PlatformBillingRepository(db), settings, provider)
            actor = CurrentUserData(
                user_id=uuid.UUID(actor_id),
                role='staff',
                is_active=True,
                is_email_verified=True,
                permission_codes=frozenset(),
                session_id=None,
                token_pcat=0,
                pwd_epoch='0',
            )
            return await service.execute_refund(actor, uuid.UUID(request_id))

    result = _run_async(_run())
    log.info('billing_refund_task_done', request_id=request_id)
    return result


@celery_app.task(
    name='app.tasks.billing.expire_subscriptions',
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={'max_retries': 2},
)
def expire_subscriptions() -> dict:
    settings = get_settings()

    async def _run() -> int:
        from app.db.session import SessionLocal
        from app.modules.platform_billing.expiry import expire_subscriptions as run_expiry

        total = 0
        async with SessionLocal() as db:
            # Batches of 500 so one run never holds thousands of row locks.
            while True:
                changed = await run_expiry(db, settings)
                total += changed
                if changed == 0:
                    break
        return total

    count = _run_async(_run())
    log.info('billing_expiry_done', count=count)
    return {'status': 'ok', 'expired': count}
