#!/usr/bin/env sh
# One image, three roles. Pick with SERVICE_ROLE=api|worker|beat (default api).
# Used as the container command on hosts like Railway; local Docker Compose passes
# its own commands and does not use this file.
set -eu

ROLE="${SERVICE_ROLE:-api}"

case "$ROLE" in
  api)
    # Idempotent; one API replica applies new migrations before serving.
    if [ "${SKIP_MIGRATIONS:-0}" != "1" ]; then
      alembic upgrade head
      # Roles and permissions (idempotent). Without them sign-up fails with
      # "roles not seeded". Creates an admin only if SEED_ADMIN_EMAIL/PASSWORD are set.
      python -m scripts.seed_identity
    fi
    exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers
    ;;
  worker)
    exec celery -A app.core.celery_app.celery_app worker --loglevel=INFO \
      --concurrency="${CELERY_CONCURRENCY:-2}" -Q email,notifications,billing,reports,scheduled
    ;;
  beat)
    # Exactly one beat service. Schedule file in /tmp: the app dir is read-only for appuser.
    exec celery -A app.core.celery_app.celery_app beat --loglevel=INFO \
      --schedule /tmp/celerybeat-schedule
    ;;
  *)
    echo "start.sh: unknown SERVICE_ROLE '$ROLE' (use api, worker or beat)" >&2
    exit 64
    ;;
esac
