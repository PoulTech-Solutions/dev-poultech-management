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
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


@celery_app.task(
    name='app.tasks.marketplace.reconcile_marketplace',
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={'max_retries': 2},
)
def reconcile_marketplace(_self: Task) -> dict:
    """Expire stale pending checkouts and release settlements past hold."""
    settings = get_settings()

    async def _run() -> dict[str, int]:
        from app.db.session import SessionLocal
        from app.modules.marketplace.service import MarketplaceService

        async with SessionLocal() as db:
            service = MarketplaceService(db, settings)
            return await service.reconcile_pending_checkouts()

    result = _run_async(_run())
    log.info('marketplace_reconcile_done', **result)
    return {'status': 'ok', **result}
