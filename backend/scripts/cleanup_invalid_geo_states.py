"""Remove invalid geo rows (e.g. state='Null') left by noisy CSV sources.

  python -m scripts.cleanup_invalid_geo_states
"""

from __future__ import annotations

import asyncio
import sys

from sqlalchemy import delete, or_

from app.db.models.geo import GeoPincode
from app.db.session import SessionLocal


async def _run() -> int:
    async with SessionLocal() as db:
        result = await db.execute(
            delete(GeoPincode).where(
                or_(
                    GeoPincode.state.is_(None),
                    GeoPincode.state == '',
                    GeoPincode.state.ilike('null'),
                    GeoPincode.state.ilike('na'),
                    GeoPincode.state.ilike('nil'),
                    GeoPincode.state.ilike('none'),
                )
            )
        )
        await db.commit()
        removed = result.rowcount or 0
    print(f'Removed {removed} invalid geo_pincodes row(s)')
    try:
        from app.core.redis_conn import get_redis

        redis = get_redis()
        cleared = 0
        async for key in redis.scan_iter(match='geo:v2:catalog*', count=200):
            await redis.delete(key)
            cleared += 1
        print(f'Cleared {cleared} geo catalog cache key(s)')
    except Exception as exc:  # noqa: BLE001
        print(f'cache clear skipped: {exc}', file=sys.stderr)
    return 0


def main() -> None:
    raise SystemExit(asyncio.run(_run()))


if __name__ == '__main__':
    main()
