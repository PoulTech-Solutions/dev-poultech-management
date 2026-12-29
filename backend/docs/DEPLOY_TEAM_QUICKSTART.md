# Deployment team — local stack quickstart

**Scope:** Docker on a developer or QA machine (`localhost` only). No cloud host config in this repo.

## One command (Windows)

From `backend/`:

```powershell
.\setup-dev-docker.ps1 -BringUp
```

Creates `.env` from example if missing, generates JWT keys, starts **postgres, redis, migrate, api, worker, beat**, waits for `/health/ready`, runs **`bootstrap_dev --all`**.

## After every `git pull`

| If the pull includes… | Run |
|----------------------|-----|
| New files under `alembic/versions/` | `docker compose --profile app run --rm migrate` then restart **api** if migrate did not already |
| Changes under `app/tasks/` or Celery beat schedule | `docker compose --profile app restart worker beat` |
| New bootstrap scripts or first wallet/geo on an **old** DB | `docker compose exec api python -m scripts.bootstrap_dev --all` (safe to repeat; skips when data exists) |
| Only `app/**/*.py` (API routes) | Usually nothing — api auto-reloads |
| `requirements.txt` | `docker compose --profile app up -d --build --force-recreate api worker beat` |

**Do not run API without worker + beat** when testing subscriptions: expiry and async billing jobs need Celery.

## What `--all` provides (no manual SQL)

- Roles and permissions (`seed_identity`)
- India geo from bundled gzip (`seed_locations --if-needed`)
- Geo cleanup + label normalize
- **Refer & Earn defaults** (`seed_referral_program` → `platform_billing_settings`; programme is **enabled** with default reward amounts)
- NECC egg sheets (if `MARKET_SYNC_ENABLED=true`)
- Marketplace demo catalogue

Wallet **tables** come from **Alembic** only (no wallet seed rows).

## Refer & Earn (product, not compose)

Bootstrap seeds **default rules**. Admins change amounts / toggles in the app (**Wallet → Refer & Earn** tab) under billing settings permission. Until admin saves, defaults from seed apply.

## Manual smoke (happy path)

Use Mailpit (`--profile mailpit`) if OTP is on; with `OTP_ENABLED=false`, register/login per your `.env`.

1. **Register** a farmer → profile + geo pincode resolves.
2. **Billing** → pick plan → checkout (mock Razorpay if `BILLING_ALLOW_MOCK_PAYMENTS=true`).
3. **Wallet** tab → balance loads from `GET /wallet`.
4. **Refer** → copy link; second user registers with `?ref=` or applies code post-signup.
5. **Checkout with wallet** → `use_wallet` on subscription checkout when balance allows.

API check: `GET http://localhost:8000/health/ready` → 200.

Full detail: workspace [LOCAL_DOCKER_RUNBOOK.md](../../../docs/LOCAL_DOCKER_RUNBOOK.md) and [readme.md](../readme.md).