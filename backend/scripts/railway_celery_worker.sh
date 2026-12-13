#!/usr/bin/env sh
# Railway Celery worker — email + market sync + billing queues.
set -eu
. "$(dirname "$0")/railway_runtime_env.sh"

echo "railway_celery_worker: MARKET_SYNC_ENABLED=${MARKET_SYNC_ENABLED:-true} queues=email,notifications,billing,reports,scheduled"

exec celery -A app.core.celery_app.celery_app worker \
  --loglevel=INFO \
  --concurrency="${CELERY_CONCURRENCY:-2}" \
  -Q email,notifications,billing,reports,scheduled
