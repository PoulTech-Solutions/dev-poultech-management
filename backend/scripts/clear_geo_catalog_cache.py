"""Clear Redis geo catalog lists (states/districts/tehsils) after a DB import.

  python -m scripts.clear_geo_catalog_cache
"""

from __future__ import annotations

import asyncio
import sys


async def _run() -> int:
    from app.core.redis_conn import get_redis

    redis = get_redis()
    removed = 0
    async for key in redis.scan_iter(match='geo:v2:catalog*', count=200):
        await redis.delete(key)
        removed += 1
    print(f'Cleared {removed} geo catalog cache key(s)')
    return 0


def main() -> None:
    raise SystemExit(asyncio.run(_run()))


if __name__ == '__main__':
    main()
