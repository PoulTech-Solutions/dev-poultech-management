# Deploying the backend (staging and production)

One image (`backend/Dockerfile`), one env template (`backend/.env.example`). There are no
per-environment `.env.*` files in the repo: the hosting platform's variables are the config.
The same names go in every environment; only the values differ.

## Processes

The image runs `scripts/start.sh`, which picks a role from `SERVICE_ROLE`:

| Service | `SERVICE_ROLE` | What it does |
|---------|----------------|--------------|
| API | `api` (default) | `alembic upgrade head`, then uvicorn on `$PORT` |
| Worker | `worker` | Celery worker on all queues |
| Beat (exactly one) | `beat` | Celery beat (schedules) |

Without Worker + Beat: no OTP emails, no NECC egg-rate refresh, no Razorpay webhook
processing, no daily subscription expiry. Never run more than one Beat.
Set `SKIP_MIGRATIONS=1` on the API if migrations run in a separate release step.

## Railway

1. One project with Postgres and Redis plugins.
2. Three services from this GitHub repo, each with **Root Directory = `backend`**
   (`railway.toml` makes them build the Dockerfile and run `scripts/start.sh`).
   Set `SERVICE_ROLE` to `api`, `worker`, `beat`. Health check path on the API only: `/health/live`.
3. Shared variables on all three:
   - `DATABASE_URL=${{Postgres.DATABASE_URL}}` (the app converts it to asyncpg itself)
   - `REDIS_URL=${{Redis.REDIS_URL}}` (Celery uses it when `CELERY_*` are unset)
   - `JWT_PRIVATE_KEY`, `JWT_PUBLIC_KEY`: the PEM text (generate with `python scripts/gen_keys.py`
     from the repo root, or openssl). Keep the same pair across deploys or every user is logged out.
   - `EMAIL_BACKEND=brevo`, `BREVO_API_KEY`, `SMTP_FROM` (a Brevo-verified sender).
     Railway blocks outbound SMTP on most plans, so `smtp` will time out there.
   - the rest of the prod list below.
4. Deploy. The API applies migrations on start, then serves.

## Every deploy

1. Migrations run automatically on API start (single head: `alembic heads` prints one revision).
2. Check `GET /health/live` (process up) and `GET /health/ready` (database + Redis reachable).

## Required variables when `APP_ENV=prod`

The app refuses to start in prod when any of these are wrong:

- `DATABASE_URL`, `REDIS_URL` (`CELERY_BROKER_URL` / `CELERY_RESULT_BACKEND` optional)
- `JWT_PRIVATE_KEY` + `JWT_PUBLIC_KEY` (PEM text), or `*_PATH` to mounted files; `JWT_KEY_ID`. Never commit keys.
- `OTP_HMAC_SECRET` (at least 32 characters)
- `EMAIL_BACKEND=brevo` + `BREVO_API_KEY` (or `smtp` + `SMTP_*` where SMTP is allowed); console is rejected in prod
- `GOOGLE_CLIENT_ID` (same Web client ID as the frontend's `EXPO_PUBLIC_GOOGLE_WEB_CLIENT_ID`)
- `CORS_ORIGINS` = the deployed frontend origin(s), comma separated, https (e.g. the Vercel domain)
- `RAZORPAY_MODE=test` or `live` with `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`.
  `RAZORPAY_MODE=mock` would accept fake payments, so prod rejects it unless
  `BILLING_ALLOW_MOCK_PAYMENTS=true` is set on purpose for a demo server.

Recommended: `TRUST_FORWARDED_FOR=true` behind the platform proxy, `RATE_LIMIT_ENABLED=true`,
`LOG_LEVEL=INFO`.

## Razorpay webhook

Point the Razorpay dashboard webhook at `https://<api-host>/api/v1/webhooks/razorpay`
(event: `payment.captured`) with the same secret as `RAZORPAY_WEBHOOK_SECRET`.
The webhook and the app's verify call are both safe to repeat; a payment is recorded once.

## Optional switches

- `BILLING_REVOKE_ACCESS_ON_EXPIRY=false` (default): Farm Mitra stays open when a plan lapses (Phase 1).
- Refer & Earn amounts are not env vars: billing admins change them in the app
  (Billing admin -> Refer & Earn). Defaults: Rs 100 / Rs 50, wallet up to 50% of a plan.

## Frontend on Vercel

The web app calls `/api/v1` on its own domain and Vercel forwards it to Railway
(`vercel.json` rewrite in the frontend repo). That keeps the refresh cookie first-party.
Change the Railway URL in `vercel.json` if the API service URL changes.
