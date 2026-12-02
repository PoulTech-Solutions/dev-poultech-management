# One image, three entrypoints (api, worker, migrate) - see docker-compose.yml.
# Rebuild this image when requirements.txt (or the base Python image) changes.
# App Python is bind-mounted in compose with uvicorn --reload — do not rebuild for .py edits.
# Avoid `# syntax=docker/dockerfile:1` on Desktop: the BuildKit frontend gRPC can drop mid-build.

FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /srv/poultech

# Dependencies first, so a code change does not reinstall the world.
COPY requirements.txt ./
# Progress visible so slow installs don't look hung; retry once on transient network errors.
RUN pip install --default-timeout=120 -r requirements.txt

COPY . .

# Never run as root: a request-handling bug should not be a container escape.
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin appuser \
    && chown -R appuser:appuser /srv/poultech
USER appuser

# Private keys are never baked into the image. Local: mount files.
# Railway: set JWT_PRIVATE_KEY / JWT_PUBLIC_KEY secrets; railway_start.sh writes them.
ENV JWT_PRIVATE_KEY_PATH=/tmp/poultech-keys/jwt_private.pem \
    JWT_PUBLIC_KEY_PATH=/tmp/poultech-keys/jwt_public.pem

EXPOSE 8000

# /health/live answers even when Postgres is down - that is the point of splitting
# liveness from readiness, a failing check here would restart the pod forever.
# Celery worker/beat (RAILWAY_SERVICE_ROLE=worker|beat) skip HTTP health — no port 8000.
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import os,urllib.request,sys; role=os.environ.get('RAILWAY_SERVICE_ROLE','api'); sys.exit(0) if role in ('worker','beat') else None; p=os.environ.get('PORT','8000'); sys.exit(0 if urllib.request.urlopen(f'http://127.0.0.1:{p}/health/live', timeout=2).status==200 else 1)"

# Local default. Railway overrides via railway.toml startCommand.
CMD ["sh", "scripts/railway_start.sh"]
