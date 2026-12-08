# Deploy API on Railway (trial $5)

Branch: `feature/mitra-layer-flock-railway` (Mitra layer flock code, Railway layout from `feature/admin-directory-poultry-rates`).

The Railway project **Poltech Solution** already has `api`, `celery-worker`, `celery-beat`, Postgres, and Redis. Root directory for the three app services is `backend`.

## 1. Create project (Dashboard)

1. Open [railway.com](https://railway.com) → **New Project**
2. **Deploy from GitHub** → select `PoulTech-Solutions/dev-poultech-management`  
   (push this branch first if Railway needs the new `railway.toml`)
3. Set **Root Directory** to `backend`
4. Add plugins in the same project:
   - **PostgreSQL**
   - **Redis**
5. Generate a public domain: service → **Settings** → **Networking** → **Generate domain**

## 2. Variables (API service)

| Variable | Value |
|----------|--------|
| `APP_ENV` | `dev` |
| `LOG_LEVEL` | `INFO` |
| `TRUST_FORWARDED_FOR` | `true` |
| `RATE_LIMIT_ENABLED` | `true` |
| `EMAIL_BACKEND` | `brevo` (HTTPS API — works on Railway). `smtp` is often blocked. `console` = OTP in logs |
| `EMAIL_INLINE` | `true` on single-service (no Celery worker) |
| `BREVO_API_KEY` | Brevo **API** key (`xkeysib-…`), not the SMTP key |
| `SMTP_FROM` | Verified Brevo sender email |
| `RAZORPAY_MODE` | `mock` |
| `MARKET_SYNC_ENABLED` | `false` on the API. `true` on celery-worker and celery-beat |
| `DEFAULT_ROLE_NAME` | `user` |
| `JWT_KEY_ID` | `key-2026-11` |
| `JWT_ISSUER` | `poultech-auth` |
| `JWT_AUDIENCE` | `poultech-api` |
| `OTP_HMAC_SECRET` | long random (32+ chars) |
| `JWT_PRIVATE_KEY` | full PEM text (`-----BEGIN...`) |
| `JWT_PUBLIC_KEY` | full PEM text |
| `CORS_ORIGINS` | your Vercel URL + `http://localhost:8081` |
| `GOOGLE_CLIENT_ID` | same as Expo web client ID (optional for first boot) |

**Database / Redis** (link from plugins — Railway often injects these):

- `DATABASE_URL` ← Postgres (start script rewrites to `postgresql+asyncpg://`)
- `REDIS_URL` ← Redis  
  If missing, also set `CELERY_BROKER_URL` and `CELERY_RESULT_BACKEND` to the same Redis URL.

Do **not** commit real PEMs or secrets.

### Paste JWT PEMs (PowerShell on your PC)

```powershell
Get-Content -Raw .\keys\jwt_private.pem
Get-Content -Raw .\keys\jwt_public.pem
```

Copy into Railway variables `JWT_PRIVATE_KEY` / `JWT_PUBLIC_KEY` (keep newlines).

## 3. Deploy settings

- Builder: **Dockerfile** (`backend/Dockerfile`)
- Start: `bash scripts/railway_start.sh` (set in `railway.toml`)
- Health: `GET /health/live`

## 4. After first deploy succeeds

`scripts/railway_start.sh` runs `alembic upgrade head` on boot (set `RAILWAY_SKIP_MIGRATE=1` to skip).

One-shot seed: set `RAILWAY_SEED_ON_BOOT=1` plus `SEED_ADMIN_EMAIL` / `SEED_ADMIN_PASSWORD`, redeploy, then set `RAILWAY_SEED_ON_BOOT=0`. That runs `seed_identity` only (roles, permissions, and that one admin). It does not create demo farms.

Then use `/docs` for smoke checks.

## 5. Smoke test

```text
https://YOUR-SERVICE.up.railway.app/health/live
https://YOUR-SERVICE.up.railway.app/docs
```

### OTP / email (why inbox + logs can both be empty)

| Setup | Where OTP goes |
|-------|----------------|
| `EMAIL_BACKEND=console` | Printed in **API** Railway logs (`===== DEV EMAIL =====`). Not emailed. |
| `EMAIL_BACKEND=smtp` **without** a Celery worker and **without** `EMAIL_INLINE=true` | Task sits in Redis forever → **no email, no log**. This is the usual failure. |
| `EMAIL_BACKEND=smtp` + `EMAIL_INLINE=true` | API sends via Brevo in-process. Check spam; logs show `otp_email_sent` / `smtp_connecting` (not the code). |
| `EMAIL_BACKEND=smtp` + separate Celery worker service | Worker sends mail. |

**Brevo SMTP vars (when using smtp):**

```text
EMAIL_BACKEND=smtp
EMAIL_INLINE=true
SMTP_HOST=smtp-relay.brevo.com
SMTP_PORT=587
SMTP_USE_TLS=true
SMTP_USER=<Brevo SMTP login>
SMTP_PASSWORD=<Brevo SMTP key>
SMTP_FROM=<verified sender in Brevo>
SMTP_FROM_NAME=Poultech Solution
```

Redeploy after changing variables. OTP plaintext is **never** written to logs on purpose.

Login OTP with `EMAIL_BACKEND=console` appears in **Railway → Deployments → Logs**.

Frontend: set `EXPO_PUBLIC_API_URL=https://YOUR-SERVICE.up.railway.app/api/v1`.

## 6. Cost

Trial: **$5 / 30 days**. Watch **Usage**. After trial, Hobby needs a card or you move to AWS/Render.

## 7. Celery worker + beat (market rates)

Production needs **three** app services from the same `backend` image:

| Service | `RAILWAY_SERVICE_ROLE` | Purpose |
|---------|------------------------|---------|
| `api` | `api` (default) | FastAPI |
| `celery-worker` | `worker` | Runs NECC sync + email/billing tasks |
| `celery-beat` | `beat` | Schedules NECC sync (daily + hourly) |

Start command (all three): `sh scripts/railway_start.sh`  
Role is selected by `RAILWAY_SERVICE_ROLE`.

Live NECC rates run only on the worker. Set `MARKET_SYNC_ENABLED=true` on `celery-worker` and `celery-beat`. The beat process publishes `app.tasks.market.sync_necc_egg_rates` onto the `scheduled` queue (02:00 IST for the last 12 months, and every hour for the current month). The worker listens on `email,notifications,billing,reports,scheduled`. If the worker's flag is `false`, the task logs `necc_sync_skipped` and the dashboard stays empty. The API can keep the flag `false`; it only reads Postgres.

**Empty rates / dashboard 503:** one-shot fill (API service):

```text
RAILWAY_SYNC_NECC_ON_BOOT=1   → redeploy api → wait for “NECC sync done” in logs → set back to 0
```

Or from a machine with Railway CLI + project linked:

```powershell
cd backend
railway variable set RAILWAY_SYNC_NECC_ON_BOOT=1 --service api
```

## Skip for later

- Live Razorpay (`mock` is fine)
