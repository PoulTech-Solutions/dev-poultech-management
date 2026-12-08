#!/usr/bin/env sh
# Shared Railway env bootstrap (JWT PEMs, DB URL, Redis → Celery).
# Sourced by railway_start.sh / railway_celery_*.sh. POSIX sh, LF endings.
set -eu

mkdir -p /tmp/poultech-keys

# Railway sometimes stores a PEM as one line with literal \n. Expand only that form.
write_pem() {
  dest="$1"
  raw="$2"
  mode="$3"
  RAW="$raw" DEST="$dest" python -c 'import os, pathlib; raw=os.environ["RAW"]; text=raw.replace("\\n", "\n") if "\n" not in raw and "\\n" in raw else raw; path=pathlib.Path(os.environ["DEST"]); path.write_text(text if text.endswith("\n") else text + "\n")'
  chmod "$mode" "$dest"
}

if [ -n "${JWT_PRIVATE_KEY:-}" ]; then
  write_pem /tmp/poultech-keys/jwt_private.pem "$JWT_PRIVATE_KEY" 600
fi
if [ -n "${JWT_PUBLIC_KEY:-}" ]; then
  write_pem /tmp/poultech-keys/jwt_public.pem "$JWT_PUBLIC_KEY" 644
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
  # asyncpg rejects libpq's sslmode. Railway Postgres often appends ?sslmode=require.
  case "$DATABASE_URL" in
    *sslmode=*)
      DATABASE_URL=$(printf '%s' "$DATABASE_URL" | sed 's/sslmode=/ssl=/g')
      export DATABASE_URL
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
