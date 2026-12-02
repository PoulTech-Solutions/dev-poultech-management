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

# Optional one-shot demo seed (roles, users, plans, Mitra sample farms).
if [ "${RAILWAY_SEED_ON_BOOT:-0}" = "1" ]; then
  python -m scripts.seed_identity
  python scripts/_ensure_dev_users.py
  python scripts/_seed_billing_plans.py
  python scripts/_seed_client_demo.py
fi

# Optional NECC egg sync in background (no Celery). Set RAILWAY_SYNC_NECC_ON_BOOT=1 once.
if [ "${RAILWAY_SYNC_NECC_ON_BOOT:-0}" = "1" ]; then
  echo "railway_start: starting NECC egg sync in background..."
  (MARKET_SYNC_ENABLED=true python scripts/sync_necc_egg_rates.py && echo "railway_start: NECC sync done") \
    || echo "railway_start: NECC sync failed" &
fi

PORT="${PORT:-8000}"
exec uvicorn app.main:app --host 0.0.0.0 --port "$PORT" --proxy-headers
