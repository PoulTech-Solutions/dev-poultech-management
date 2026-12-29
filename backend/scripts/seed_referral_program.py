"""Idempotent seed: default Refer & Earn rules in platform_billing_settings.

Run after migrations (included in bootstrap_dev --all):
    docker compose exec api python -m scripts.seed_referral_program
"""

from __future__ import annotations

import asyncio
import sys
import uuid
from pathlib import Path

import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.db.models.platform_billing import PlatformBillingSetting
from app.db.session import SessionLocal
from app.modules.wallet.constants import REFERRAL_SETTINGS_KEY
from app.modules.wallet.schemas import ReferralSettings

log = structlog.get_logger()


async def _run() -> int:
    defaults = ReferralSettings().model_dump()
    async with SessionLocal() as db:
        found = (
            await db.execute(
                select(PlatformBillingSetting.id).where(
                    PlatformBillingSetting.key == REFERRAL_SETTINGS_KEY
                )
            )
        ).scalar_one_or_none()
        if found is not None:
            log.info('referral_program_seed_skip', reason='already_configured')
            return 0
        stmt = pg_insert(PlatformBillingSetting).values(
            id=uuid.uuid4(),
            key=REFERRAL_SETTINGS_KEY,
            value=defaults,
        )
        await db.execute(stmt)
        await db.commit()
        log.info('referral_program_seed_ok', enabled=defaults['enabled'])
    return 0


def main() -> int:
    return asyncio.run(_run())


if __name__ == '__main__':
    raise SystemExit(main())
