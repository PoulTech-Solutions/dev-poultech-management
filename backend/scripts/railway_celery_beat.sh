#!/usr/bin/env sh
# Railway Celery beat — schedules NECC market sync (and other beat_schedule tasks).
set -eu
. "$(dirname "$0")/railway_runtime_env.sh"

exec celery -A app.core.celery_app.celery_app beat --loglevel=INFO
