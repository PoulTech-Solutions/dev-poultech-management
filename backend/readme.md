# PoulTech API (FastAPI)

Local development uses **Docker Compose** (recommended) or host `uvicorn` against Postgres on `:5433`.

## Quick start (Docker)

**Windows:** `.\setup-dev-docker.ps1` — copies `.env` if missing, generates JWT keys under `keys/`, runs `check_docker_prereqs`.

```bash
# From repo root once: JWT keys → backend/keys/
python scripts/gen_keys.py

cd backend
docker compose up -d postgres redis
docker compose --profile app up -d --build   # first time or after requirements.txt
docker compose exec api python -m scripts.seed_identity
# Optional UAT-like reference data (geo, NECC egg rates, marketplace demo):
docker compose exec api python -m scripts.bootstrap_dev --all
```

- API: http://localhost:8000 — OpenAPI `/docs`, health `/health/ready`
- After schema changes: `docker compose --profile app run --rm migrate`
- After worker/Celery changes: `docker compose --profile app restart worker beat`

Full stack (frontend :8088, migrate cadence, tests): workspace **[LOCAL_DOCKER_RUNBOOK.md](../../docs/LOCAL_DOCKER_RUNBOOK.md)**.

## Dependencies

| File | Use |
|------|-----|
| `requirements.txt` | Runtime — baked into Docker image; **rebuild** api/worker when this changes |
| `requirements-dev.txt` | pytest, ruff, mypy, fakeredis, lupa — CI and one-off test containers |

Python **3.13** in Docker; host venv should be **3.12+** to match pins.

## Config

Copy `.env.example` → `.env`. Compose overrides DB/Redis/JWT paths via `*_DOCKER` keys only.

## Docs

- Integration: `docs/FRONTEND_INTEGRATION.md`, `docs/CI.md`
- Workspace API catalog: `../../docs/api/API_REFERENCE.md`