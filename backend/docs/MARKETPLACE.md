# Shop marketplace (backend)

Server-backed **shop / cart / checkout / seller / moderation** — not egg NECC rates (`/market/*`).

Base: `/api/v1/marketplace` · OpenAPI: `http://localhost:8000/docs` · JWT required.

```text
App (Shop / Sell / Orders)
        ↓  Bearer JWT
FastAPI /api/v1/marketplace/*
        ↓
Postgres: products · carts · orders · order_items
        ↓  Razorpay (mock | test | live via shared billing provider)
Checkout create → client pay → verify → stock ↓ · cart clear
```

## Permissions

| Permission | Who | Used for |
|------------|-----|----------|
| `marketplace:read` | user, farm_owner, farm_member, staff, admin, super_admin | Browse, cart, pay, buyer orders |
| `marketplace:write` | farm_owner, farm_member, admin, super_admin | Seller listings + seller order status |
| `marketplace:moderate` | staff, admin, super_admin | Approve / reject listings |

**Seller gate (extra):** Advance Mitra plan (`platform` plan code `advance`, active/trialing). UI and API both enforce this (`advance_plan_required`). Admins skip the plan check.

## Money & status

- Prices stored as **paise**; API responses use **INR** floats for the app.
- Cart/checkout GST: **18%** (`1800` bps), same idea as Mitra billing.
- Order status: `pending_payment` → `paid` → `confirmed` → `delivered` (buyer list hides unpaid pending).
- Buyer-facing status may show `placed` for pending payment in some mappings; paid orders use `paid` / `confirmed` / `delivered`.

## APIs by purpose

### A. Catalogue (Shop tab)

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/marketplace/categories` | Category list (`Chicks`, `Feed`, `Equipment`) |
| GET | `/marketplace/products` | Search/list active products (`q`, `category`, `seller_id`, `limit`, `offset`) |
| GET | `/marketplace/products/{id}` | Product detail popup |

Product shape (summary): `{ id, name, category, description, price, unit, rating, stock, stock_qty, picture, image_url, dealer_name, dealer_phone, status, seller_user_id }`

### B. Cart (buyer)

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/marketplace/cart` | Current cart + line totals + GST |
| PUT | `/marketplace/cart/items` | Upsert qty `{ product_id, quantity }` |
| PATCH | `/marketplace/cart/items/{product_id}` | Set qty (`0` = remove) |
| DELETE | `/marketplace/cart/items/{product_id}` | Remove one line |
| DELETE | `/marketplace/cart` | Clear cart |

Server uses DB price/stock — client prices are not trusted.

### C. Checkout + pay (buyer)

| Method | Path | Purpose |
|--------|------|---------|
| POST | `/marketplace/checkout` | Create pending order + Razorpay/mock order |
| POST | `/marketplace/checkout/verify` | Verify payment; mark paid; decrement stock; clear cart |
| GET | `/marketplace/orders` | My paid orders |
| GET | `/marketplace/orders/{id}` | Order detail |

**Checkout body:** `{ phone, delivery_note?, idempotency_key }`  
**Checkout response:** `{ order_id, total_paise, currency, razorpay_order_id, razorpay_key_id, mock_mode, expires_at, subtotal, tax, total }`  
**Verify body:** `{ order_id, razorpay_payment_id, razorpay_order_id?, razorpay_signature?, payment_method? }`

Flow: `checkout` → Razorpay Checkout (or mock sheet) → `checkout/verify` with signature when `mock_mode=false`.

### D. Seller (Sell tab) — `marketplace:write` + Advance

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/marketplace/seller/products` | My listings |
| POST | `/marketplace/seller/products` | Add product |
| PATCH | `/marketplace/seller/products/{id}` | Edit price/stock/status/etc. |
| DELETE | `/marketplace/seller/products/{id}` | Soft-delete / unpublish |
| GET | `/marketplace/seller/orders` | Orders that include my products |
| PATCH | `/marketplace/seller/orders/{id}/status` | `{ status: "confirmed"\|"delivered" }` for my lines |

Create body: `{ name, category, description?, price, unit, picture?, image_url?, stock_qty?, dealer_name, dealer_phone, status? }`

### E. Moderation — `marketplace:moderate`

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/marketplace/admin/products` | All listings (`status?`, pagination) |
| POST | `/marketplace/admin/products/{id}/approve` | Set `active` |
| POST | `/marketplace/admin/products/{id}/reject` | Set `rejected` |

## Seed / local setup

```powershell
cd backend
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m scripts.seed_marketplace
```

Seeds platform catalogue from the old demo products (named dealers, `seller_user_id` null).

## Razorpay

Uses the **same** provider as Mitra `/billing` (`RAZORPAY_MODE`, keys). See `.env.example`.

| Mode | Behaviour |
|------|-----------|
| `mock` | Fake gateway order ids; app simulated pay sheet |
| `test` / `live` | Real Razorpay Orders API + Checkout.js / native SDK |

## Out of v1

Seller payouts/settlements, ratings DB, image object storage, COD, multi-currency.

## Related

- Catalog table in **API_CATALOG.md** § marketplace
- Egg rates (different module): **MARKET_EGG_RATES.md** · `/market/*`
