# Shop marketplace (backend)

Server-backed **listings → cart → prepaid checkout → webhook orders → seller notify → settlement**.

Base: `/api/v1/marketplace` · OpenAPI: `http://localhost:8000/docs` · JWT required.

```text
App (Shop / Sell / Orders)
        ↓  Bearer JWT
FastAPI /api/v1/marketplace/*
        ↓
Postgres: products · carts · checkouts · payments · orders (per seller)
          · settlements · notifications
        ↓  Razorpay (shared billing provider + /webhooks/razorpay)
Checkout → pay → verify and/or webhook capture → stock ↓ · seller notify · settlement held
```

## Payment model

**Platform collects first → settle to seller later (escrow-style).**

- One Razorpay charge for the full cart; **N seller orders** under one `checkout_id`.
- `Payment` and `Order` are separate rows. Webhook (or verified `checkout/verify`) is source of truth.
- Platform fee **5%** on seller gross; settlement **held 3 days** (or until delivered), then `payable`. Admin marks paid (Route Linked Accounts later).

## Permissions

| Permission | Who | Used for |
|------------|-----|----------|
| `marketplace:read` | user, farm_owner, farm_member, staff, admin, super_admin | Browse, cart, pay, buyer orders, notifications, refund |
| `marketplace:write` | farm_owner, farm_member, admin, super_admin | Seller listings, seller orders, settlements list |
| `marketplace:moderate` | staff, admin, super_admin | Approve listings, mark settlements paid, reconcile |

**Seller gate:** Advance Mitra plan (`advance`, active/trialing). Admins skip the plan check.

## Order / payment status

- Checkout: `pending_payment` → `paid` / `cancelled` / `refunded`
- Payment: `pending` → `captured` / `failed` / `refunded`
- Order: `pending_payment` → `paid` → `accepted` → `shipped` → `delivered` → `completed` (or `cancelled` / `refunded`)
- Settlement: `held` → `payable` → `paid` (or `reversed` / `failed`)

Buyer list hides unpaid pending. Seller is notified only after payment capture.

## APIs

### Catalogue / cart

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/marketplace/categories` | Categories |
| GET | `/marketplace/products` | Browse (`q`, `category`, `seller_id`, page) |
| GET | `/marketplace/products/{id}` | Detail |
| GET/PUT/PATCH/DELETE | `/marketplace/cart…` | Persisted cart |

### Checkout + buyer orders

| Method | Path | Purpose |
|--------|------|---------|
| POST | `/marketplace/checkout` | Lock cart into checkout + Razorpay order (`idempotency_key`) |
| POST | `/marketplace/checkout/verify` | Client verify; idempotent capture |
| GET | `/marketplace/orders` | Buyer paid orders |
| GET | `/marketplace/orders/{id}` | Detail + `payment_status` (poll while confirming) |
| POST | `/marketplace/orders/{id}/refund` | Refund before payout; reverse settlement |

**Checkout response:** `{ order_id, checkout_id, order_ids, payment_status, total_paise, currency, razorpay_*, mock_mode, expires_at, subtotal, tax, total }`

### Notifications

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/marketplace/notifications` | In-app inbox (`unread_only`) |
| POST | `/marketplace/notifications/{id}/read` | Mark read |

### Seller

| Method | Path | Purpose |
|--------|------|---------|
| CRUD | `/marketplace/seller/products` | Listings (Advance) |
| GET | `/marketplace/seller/orders` | Incoming paid orders |
| PATCH | `/marketplace/seller/orders/{id}/status` | `accepted` / `shipped` / `delivered` |
| GET | `/marketplace/seller/settlements` | Payout ledger |

### Admin

| Method | Path | Purpose |
|--------|------|---------|
| GET/POST | `/marketplace/admin/products…` | Moderate listings |
| GET | `/marketplace/admin/settlements` | All settlements |
| POST | `/marketplace/admin/settlements/{id}/mark-paid` | Manual payout |
| POST | `/marketplace/admin/reconcile` | Expire stale checkouts; release holds |

## Webhooks & jobs

- Razorpay events hit `/api/v1/webhooks/razorpay` (same as Mitra billing). If no platform subscription order matches `gateway_order_id`, marketplace capture runs.
- Celery beat: `app.tasks.marketplace.reconcile_marketplace` every 15 minutes.

## Seed / local

```powershell
cd backend
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m scripts.seed_marketplace
```

## COD (temporary client policy)

`payment_method=cod` on `POST /marketplace/checkout/verify` confirms the checkout **without** Razorpay signature checks. Online methods (`upi` / `card` / `netbanking`) remain supported for later. Frontend flag: `MARKETPLACE_COD_ONLY`.

API order `status` for a confirmed COD order is returned as **`cod`** (not `paid`) until the seller moves it to accepted/shipped/delivered — cash is still due on delivery.

## Out of scope (later)

Razorpay Route Linked Accounts, partial line refunds, disputes UI, image object storage.
