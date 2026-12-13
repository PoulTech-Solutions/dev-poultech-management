#!/usr/bin/env sh
# Railway start: materialize JWT PEMs from env, normalize DB URL, migrate, run uvicorn.
# POSIX sh only (Railway may invoke via sh, not bash). Use LF line endings.
#
# Multi-role (same image): set RAILWAY_SERVICE_ROLE=api|worker|beat
set -eu

. "$(dirname "$0")/railway_runtime_env.sh"

ROLE="${RAILWAY_SERVICE_ROLE:-api}"

case "$ROLE" in
  worker)
    exec sh "$(dirname "$0")/railway_celery_worker.sh"
    ;;
  beat)
    exec sh "$(dirname "$0")/railway_celery_beat.sh"
    ;;
esac

# Apply schema on boot (idempotent). Skip with RAILWAY_SKIP_MIGRATE=1.
if [ "${RAILWAY_SKIP_MIGRATE:-0}" != "1" ]; then
  alembic upgrade head
fi

# Optional one-shot seed: roles, permissions, and SEED_ADMIN_EMAIL / SEED_ADMIN_PASSWORD.
# Shed demo data is not seeded here. A shed now requires a parent farm.
if [ "${RAILWAY_SEED_ON_BOOT:-0}" = "1" ]; then
  python -m scripts.seed_identity
fi

# Optional NECC egg sync in background (no Celery). Set RAILWAY_SYNC_NECC_ON_BOOT=1 once.
if [ "${RAILWAY_SYNC_NECC_ON_BOOT:-0}" = "1" ]; then
  echo "railway_start: starting NECC egg sync in background..."
  (MARKET_SYNC_ENABLED=true python scripts/sync_necc_egg_rates.py && echo "railway_start: NECC sync done") \
    || echo "railway_start: NECC sync failed" &
fi

# Optional full India Post geo import (states/districts/tehsils/pincodes).
# Set RAILWAY_IMPORT_GEO_ON_BOOT=1 once, wait for logs, then set back to 0.
if [ "${RAILWAY_IMPORT_GEO_ON_BOOT:-0}" = "1" ]; then
  echo "railway_start: importing India pincode directory in background..."
  (
    python -m scripts.import_india_pincodes \
      && echo "railway_start: geo pincode import done"
  ) || echo "railway_start: geo pincode import failed" &
fi

# Optional: remove invalid CSV rows + flush Redis geo catalogs.
if [ "${RAILWAY_CLEAR_GEO_CACHE_ON_BOOT:-0}" = "1" ]; then
  echo "railway_start: cleaning invalid geo rows + catalog cache..."
  python -m scripts.cleanup_invalid_geo_states \
    || echo "railway_start: geo cleanup failed"
  python -m scripts.clear_geo_catalog_cache \
    || echo "railway_start: geo catalog cache clear failed"
fi

PORT="${PORT:-8000}"
exec uvicorn app.main:app --host 0.0.0.0 --port "$PORT" --proxy-headers
