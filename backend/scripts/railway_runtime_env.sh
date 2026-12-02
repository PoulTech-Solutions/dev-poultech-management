#!/usr/bin/env sh
# Shared Railway env bootstrap (JWT PEMs, DB URL, Redis → Celery).
# Sourced by railway_start.sh / railway_celery_*.sh. POSIX sh, LF endings.
set -eu

mkdir -p /tmp/poultech-keys

if [ -n "${JWT_PRIVATE_KEY:-}" ]; then
  printf '%s\n' "$JWT_PRIVATE_KEY" > /tmp/poultech-keys/jwt_private.pem
  chmod 600 /tmp/poultech-keys/jwt_private.pem
fi
if [ -n "${JWT_PUBLIC_KEY:-}" ]; then
  printf '%s\n' "$JWT_PUBLIC_KEY" > /tmp/poultech-keys/jwt_public.pem
  chmod 644 /tmp/poultech-keys/jwt_public.pem
fi

export JWT_PRIVATE_KEY_PATH="${JWT_PRIVATE_KEY_PATH:-/tmp/poultech-keys/jwt_private.pem}"
export JWT_PUBLIC_KEY_PATH="${JWT_PUBLIC_KEY_PATH:-/tmp/poultech-keys/jwt_public.pem}"

if [ -n "${DATABASE_URL:-}" ]; then
  case "$DATABASE_URL" in
    postgresql+asyncpg://*) ;;
    postgres://*)
      export DATABASE_URL="postgresql+asyncpg://${DATABASE_URL#postgres://}"
      ;;
    postgresql://*)
      export DATABASE_URL="postgresql+asyncpg://${DATABASE_URL#postgresql://}"
      ;;
  esac
fi

if [ -z "${REDIS_URL:-}" ] && [ -n "${REDIS_PRIVATE_URL:-}" ]; then
  export REDIS_URL="$REDIS_PRIVATE_URL"
fi
if [ -z "${CELERY_BROKER_URL:-}" ] && [ -n "${REDIS_URL:-}" ]; then
  export CELERY_BROKER_URL="$REDIS_URL"
fi
if [ -z "${CELERY_RESULT_BACKEND:-}" ] && [ -n "${REDIS_URL:-}" ]; then
  export CELERY_RESULT_BACKEND="$REDIS_URL"
fi
