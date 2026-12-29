"""Idempotent dev data bootstrap after Docker migrate (roles, optional geo, NECC, marketplace demo).

Run inside the api container or from backend/ with DATABASE_URL pointing at Postgres:

    docker compose exec api python -m scripts.bootstrap_dev
    docker compose exec api python -m scripts.bootstrap_dev --all

Options:
    --skip-identity     Skip roles/permissions seed (default: run seed_identity)
    --geo-seed          Seed all-India from data/india_locations.csv.gz (--if-needed; fast)
    --geo               Import India pincodes from default public CSV (network; ~minutes)
    --geo-cleanup       Remove invalid state rows (null/na) and clear geo Redis catalog cache
    --geo-normalize     Trim/dedupe labels on existing geo rows (run after --geo)
    --necc              Sync NECC egg rate sheets (needs MARKET_SYNC_ENABLED=true)
    --necc-current      Current month only (faster)
    --marketplace       Seed demo marketplace catalogue (idempotent)
    --referral-program  Default Refer & Earn rules (platform_billing_settings; idempotent)
    --all               identity + geo-seed path + referral defaults + NECC + marketplace demo
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import sys
from collections.abc import Callable


def _run_module(mod_name: str, attr: str = 'main') -> None:
    mod = importlib.import_module(mod_name)
    fn: Callable[[], object] = getattr(mod, attr)
    result = fn()
    if isinstance(result, int) and result != 0:
        raise SystemExit(result)


def _parse() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--skip-identity', action='store_true')
    parser.add_argument(
        '--geo-seed',
        action='store_true',
        help='Seed from bundled india_locations.csv.gz (skips when already loaded)',
    )
    parser.add_argument('--geo', action='store_true', help='Import pincodes from public CSV (network)')
    parser.add_argument('--geo-cleanup', action='store_true')
    parser.add_argument('--geo-normalize', action='store_true', help='Normalize geo_pincodes labels in DB')
    parser.add_argument('--necc', action='store_true')
    parser.add_argument('--necc-current', action='store_true')
    parser.add_argument('--marketplace', action='store_true')
    parser.add_argument(
        '--referral-program',
        action='store_true',
        help='Seed default referral_program settings when missing',
    )
    parser.add_argument('--all', action='store_true')
    return parser.parse_args()


def main() -> int:
    args = _parse()
    if args.all:
        args.geo_cleanup = True
        args.geo_seed = True
        args.geo_normalize = True
        args.necc = True
        args.marketplace = True
        args.referral_program = True

    if not args.skip_identity:
        print('==> seed_identity (roles, permissions)')
        _run_module('scripts.seed_identity')

    if args.geo_cleanup:
        print('==> cleanup_invalid_geo_states')
        _run_module('scripts.cleanup_invalid_geo_states')

    if args.geo_seed:
        print('==> seed_locations (gzip; --if-needed)')
        from scripts.seed_locations import run as seed_run

        code = asyncio.run(seed_run(if_needed=True))
        if code != 0:
            return code

    if args.geo:
        print('==> import_india_pincodes (upsert by pincode; title-cased state/district)')
        from scripts.import_india_pincodes import _DEFAULT_URL
        from scripts.import_india_pincodes import _run as import_run

        code = asyncio.run(import_run(csv_path=None, url=_DEFAULT_URL))
        if code != 0:
            return code

    if args.geo_normalize:
        print('==> normalize_geo_catalog')
        from scripts.normalize_geo_catalog import _run as normalize_run

        code = asyncio.run(normalize_run())
        if code != 0:
            return code

    if args.necc or args.necc_current:
        print('==> sync_necc_egg_rates')
        from scripts.sync_necc_egg_rates import _run as necc_run

        code = asyncio.run(necc_run(current_only=args.necc_current and not args.necc))
        if code != 0:
            return code

    if args.marketplace:
        print('==> seed_marketplace')
        _run_module('scripts.seed_marketplace')

    if args.referral_program:
        print('==> seed_referral_program (default Refer & Earn rules)')
        _run_module('scripts.seed_referral_program')

    if not any(
        [
            not args.skip_identity,
            args.geo_cleanup,
            args.geo_seed,
            args.geo,
            args.geo_normalize,
            args.necc or args.necc_current,
            args.marketplace,
            args.referral_program,
        ]
    ):
        print('Nothing to do. Try --all or individual flags.', file=sys.stderr)
        return 1

    print('bootstrap_dev finished OK')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
