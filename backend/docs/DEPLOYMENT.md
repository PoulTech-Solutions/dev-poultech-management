# Deploying the backend (staging and production)

One image (`backend/Dockerfile`), one env template (`backend/.env.example`). There are no
per-environment `.env.*` files in the repo: the hosting platform's variables are the config.
The same names go in every environment; only the values differ.

## Processes

Run the same image three times with different start commands:

| Process | Command |
|---------|---------|
| API | `uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers` (the image default) |
| Worker | `celery -A app.core.celery_app.celery_app worker --loglevel=INFO --concurrency=2 -Q email,notifications,billing,reports,scheduled` |
| Beat (exactly one) | `celery -A app.core.celery_app.celery_app beat --loglevel=INFO` |

Without Worker + Beat: no OTP emails, no NECC egg-rate refresh, no Razorpay webhook
processing, no daily subscription expiry. Never run more than one Beat.

## Every deploy

1. Run migrations before the new API starts (pre-deploy / release command):
   `alembic upgrade head`
   There must be one head: `alembic heads` prints a single revision.
2. Start API, then Worker and Beat.
3. Check `GET /health/live` (process up) and `GET /health/ready` (database + Redis reachable).

## Required variables when `APP_ENV=prod`

The app refuses to start in prod when any of these are wrong:

- `DATABASE_URL`, `REDIS_URL`, `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND`
- `JWT_PRIVATE_KEY_PATH`, `JWT_PUBLIC_KEY_PATH` (mount the PEM files as secrets; never commit them), `JWT_KEY_ID`
- `OTP_HMAC_SECRET` (at least 32 characters)
- `EMAIL_BACKEND=smtp` plus `SMTP_*` (console is rejected in prod)
- `GOOGLE_CLIENT_ID` (same Web client ID as the frontend's `EXPO_PUBLIC_GOOGLE_WEB_CLIENT_ID`)
- `CORS_ORIGINS` = the deployed frontend origin(s), comma separated, https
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
