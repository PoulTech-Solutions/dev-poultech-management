"""Print whether local Docker prerequisites exist (no network, no compose).

Run from backend/:
    python -m scripts.check_docker_prereqs

Exits 0 when .env and JWT keys are present; 1 otherwise.
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ENV_FILE = BACKEND / '.env'
KEYS_DIR = BACKEND / 'keys'
PRIVATE = KEYS_DIR / 'jwt_private.pem'
PUBLIC = KEYS_DIR / 'jwt_public.pem'


def main() -> int:
    ok = True
    if not ENV_FILE.is_file():
        print('MISSING: backend/.env — copy from .env.example', file=sys.stderr)
        ok = False
    else:
        print('OK: backend/.env')

    if not PRIVATE.is_file() or not PUBLIC.is_file():
        print(
            'MISSING: backend/keys/jwt_private.pem and jwt_public.pem — '
            'from dev-poultech-management repo root run: python scripts/gen_keys.py',
            file=sys.stderr,
        )
        ok = False
    else:
        print('OK: backend/keys JWT pair')

    if ok:
        print('\nNext (Windows one-shot): .\\setup-dev-docker.ps1 -BringUp')
        print('Or manually:')
        print('  docker compose up -d postgres redis')
        print('  docker compose --profile app up -d --build   # migrate + api + worker + beat')
        print('  docker compose exec api python -m scripts.bootstrap_dev --all')
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
