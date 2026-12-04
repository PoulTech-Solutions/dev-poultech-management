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
    """Run async NECC sync from Celery (fork worker must not reuse pytest's loop)."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


@celery_app.task(
    name='app.tasks.market.sync_necc_egg_rates',
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={'max_retries': 2},
    soft_time_limit=840,
    time_limit=900,
)
def sync_necc_egg_rates(_self: Task, current_only: bool = False) -> dict:
    settings = get_settings()
    if not settings.market_sync_enabled:
        log.info('necc_sync_skipped', reason='disabled')
        return {'status': 'skipped'}

    async def _run() -> int:
        from app.db.session import SessionLocal
        from app.modules.market.service import MarketService

        async with SessionLocal() as db:
            service = MarketService(db, settings)
            if current_only:
                return await service.sync_necc()
            return await service.sync_recent_months()

    try:
        rows = _run_async(_run())
        return {'status': 'ok', 'rows': rows}
    except Exception as exc:
        log.warning('necc_sync_task_failed', error=str(exc))
        raise
