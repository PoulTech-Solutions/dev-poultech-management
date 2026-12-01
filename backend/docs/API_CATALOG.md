# PoulTech Backend API Catalog

Base URL: `http://localhost:8000/api/v1`  
OpenAPI: `http://localhost:8000/docs`

Auth header (protected routes): `Authorization: Bearer <access_token>`  
Refresh CSRF header: `X-Poultech-Refresh: 1`

---

## 1. Roles & permissions matrix

| Permission | user | farm_owner | farm_member | staff | admin | super_admin |
|---|---|---|---|---|---|---|
| `poultry_info:read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `market:rates:manage` | | | | ✓ | ✓ | ✓ |
| `marketplace:read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `marketplace:write` | | ✓ | ✓ | | ✓ | ✓ |
| `marketplace:moderate` | | | | ✓ | ✓ | ✓ |
| `services:read` | | ✓ | ✓ | ✓ | ✓ | ✓ |
| `services:write` | | ✓ | | | | |
| `services:fulfil` | | | | ✓ | ✓ | ✓ |
| `mitra:read` / `write` / `delete` | ✓* | ✓* | | | | |
| `admin:mitra:read` | | | | | ✓ | ✓ |
| `user:read:self` / `write:self` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `user:delete:self` | ✓ | ✓ | | | ✓ | ✓ |
| `admin:users:read` | | | | ✓ | ✓ | ✓ |
| `admin:users:manage` | | | | | ✓ | ✓ |
| `admin:roles:promote` | | | | | | ✓ |
| `billing:checkout` | ✓ | ✓ | | | | |
| `billing:subscribers:read` | | | | ✓ | ✓ | ✓ |
| `billing:leads:read` | | | | ✓ | ✓ | ✓ |
| `billing:refund:request` | | | | ✓ | ✓ | ✓ |
| `billing:refund:approve` | | | | | ✓ | ✓ |
| `billing:plans:manage` | | | | | ✓ | ✓ |
| `billing:coupons:manage` | | | | | ✓ | ✓ |
| `billing:discount:assign` | | | | | ✓ | ✓ |
| `billing:settings:manage` | | | | | ✓ | ✓ |

\* Mitra owner APIs also require role `user`|`farm_owner` **and** `profile.mitra_purchased=true` (`mitra_not_purchased` / `mitra_owner_only` otherwise).

**Create-user rules (`POST /admin/users`):**

| Actor | Can create |
|-------|------------|
| `super_admin` | `admin`, `staff` |
| `admin` | `staff` only |

---

## 2. Module → APIs (by role access)

Legend: **Public** = no JWT · **Any JWT** = logged-in any role · then role names that hold the required permission.

### 2.1 Auth — `/auth` (mostly public)

| Method | Path | Access | Request | Response |
|--------|------|--------|---------|----------|
| POST | `/auth/signup` | Public | `{ email, first_name, last_name, phone, password, confirm_password }` | Challenge `{ otp_session_id, purpose, expires_in, resend_after, masked_destination }` · `202` |
| POST | `/auth/verify-email` | Public | `{ otp_session_id, otp, purpose:"signup" }` | `{ message }` |
| POST | `/auth/login` | Public | `{ email, password, remember_me?, confirm_device_switch? }` | Challenge (same shape) |
| POST | `/auth/verify-otp` | Public | `{ otp_session_id, otp, purpose, remember_me?, confirm_device_switch? }` | Tokens: `{ access_token, token_type, expires_in, role, session_id, must_verify_email }` + httpOnly cookie `poultech_refresh` |
| POST | `/auth/resend-otp` | Public | `{ otp_session_id, purpose }` | Challenge |
| POST | `/auth/refresh` | Cookie/body + header `X-Poultech-Refresh: 1` | optional `{ refresh_token }` | Same token response (rotated refresh) |
| POST | `/auth/logout` | Any JWT | — | `204` (clears refresh cookie) |
| POST | `/auth/forgot-password` | Public | `{ email }` | Challenge (generic if unknown) |
| POST | `/auth/reset-password` | Public | `{ otp_session_id, otp, password, confirm_password }` | `{ message }` |
| POST | `/auth/password/change` | Any JWT | `{ current_password, password, confirm_password }` | `{ message }` |
| POST | `/auth/google` | Public | `{ id_token }` | Tokens + `{ is_new_user, auth_provider:"google" }` |
| POST | `/auth/restore` | Public | `{ email }` | Challenge / generic |
| POST | `/auth/restore/confirm` | Public | `{ otp_session_id, otp, purpose:"restore" }` | Tokens |

---

### 2.2 Profile — `/me`

| Method | Path | Access | Request | Response |
|--------|------|--------|---------|----------|
| GET | `/me` | Any JWT | — | Profile: `{ user_id, email, role, first_name, last_name, phone, address_*, village_city, district, tehsil, state, pincode, country, avatar_url, preferred_language, region, market_preferred_zone, is_profile_complete, is_email_verified, must_verify_email, permissions[], mitra_purchased, created_at, last_login_at, ... }` |
| PATCH | `/me/profile` | Any JWT | Partial: `{ first_name?, last_name?, phone?, address_line1?, address_line2?, village_city?, district?, tehsil?, state?, pincode?, preferred_language?, region?, market_preferred_zone? }` | Profile object |
| POST | `/me/email` | Any JWT | `{ new_email, password }` | Challenge `202` |
| POST | `/me/email/confirm` | Any JWT | `{ otp_session_id, otp, purpose:"email_change" }` | Fresh tokens + `{ profile }` |
| GET | `/me/sessions` | Any JWT | — | `{ sessions: [...] }` |
| DELETE | `/me/sessions/{session_id}` | Any JWT | — | `204` |
| DELETE | `/me` | JWT + `user:delete:self` | `{ password }` | `{ message }` + clears cookie |

---

### 2.3 Geo — `/geo` (public, rate-limited)

| Method | Path | Access | Query / body | Response |
|--------|------|--------|--------------|----------|
| GET | `/geo/states` | Public | — | `{ items: string[] }` |
| GET | `/geo/districts` | Public | `state` | `{ items: string[] }` |
| GET | `/geo/tehsils` | Public | `state`, `district` | `{ items: string[] }` |
| GET | `/geo/offices` | Public | `state`, `district`, `tehsil?`, `q?`, `limit?` | `{ items: [{ name, pincode, ... }] }` |
| GET | `/geo/pincodes` | Public | `state`, `district`, `tehsil?`, `limit?` | `{ items: [...] }` |
| GET | `/geo/pincodes/search` | Public | `q`, `limit?` | `{ items: [...] }` |
| GET | `/geo/pincodes/{pincode}` | Public | path | Single pincode item |

---

### 2.4 Market — `/market`

Read endpoints: **Any JWT**. Write preference: Any JWT. Admin poultry: `market:rates:manage` → **staff / admin / super_admin**.

| Method | Path | Access | Query / body | Response |
|--------|------|--------|--------------|----------|
| GET | `/market/zones` | Any JWT | `include_today?` | `{ zones:[{ name, state?, today_value?, today_change? }], default_zone }` |
| GET | `/market/dashboard` | Any JWT | `zone?` | `{ metadata:{ selected_zone, resolved_zone, match_status, price_as_of, is_live_today, ... }, rates:[MarketRateCard], ticker:[...] }` |
| PATCH | `/market/zone-preference` | Any JWT | `{ zone }` | `{ market_preferred_zone }` |
| GET | `/market/eggs/cities-today` | Any JWT | — | `{ zones:[ticker], as_of }` |
| GET | `/market/eggs/coverage` | Any JWT | `zone` | Coverage (calendar days with data) |
| GET | `/market/eggs/trend` | Any JWT | `zone`, `window=days\|month\|year`, `year?`, `month?`, `week?` | `{ points:[{ date, value }], ... }` |
| GET | `/market/eggs/sheet` | Any JWT | `zone`, `year`, `month` | Month sheet of daily egg prices |
| GET | `/market/eggs/compare` | Any JWT | `zones` (comma-separated) | `{ zones:[ticker], as_of }` |
| GET | `/market/poultry/coverage` | Any JWT | `product=culls\|broilers`, `zone` | Coverage |
| GET | `/market/poultry/trend` | Any JWT | `product`, `zone`, `window`, `year?`, `month?`, `week?` | Trend |
| GET | `/market/poultry/sheet` | Any JWT | `product`, `zone`, `year`, `month` | Poultry month sheet |
| GET | `/market/admin/district-hubs` | staff+ | `q?`, `state?`, `hub?`, `limit`, `offset` | Paginated district→hub map |
| GET | `/market/admin/poultry-rates` | staff+ | `product`, `zone` | Manual rate calendar for hub |
| PUT | `/market/admin/poultry-rates` | staff+ | `{ product, zone, today, yesterday?, tomorrow?, apply_all_zones? }` | Upsert result |

`MarketRateCard`: `{ id, title, unit, value, previousValue, nextValue, month[], year[], history[], live, source, zone, month_average?, necc_sheet_average? }`

---

### 2.4b Shop marketplace — `/marketplace`

**Not** egg NECC rates (`/market/*`). Shop catalogue, server cart, Razorpay checkout, seller listings, moderation.  
Detail + flows: **docs/MARKETPLACE.md**.

Permissions: `marketplace:read` (browse/cart/pay), `marketplace:write` + Advance plan (sell), `marketplace:moderate` (staff+).

| Method | Path | Access | Request / query | Purpose / response |
|--------|------|--------|-----------------|-------------------|
| GET | `/marketplace/categories` | read | — | `{ items:["Chicks","Feed","Equipment"] }` |
| GET | `/marketplace/products` | read | `q?`, `category?`, `seller_id?`, `limit`, `offset` | Active catalogue `{ items, total, limit, offset }` |
| GET | `/marketplace/products/{id}` | read | — | Product detail |
| GET | `/marketplace/cart` | read | — | Cart lines + GST totals |
| PUT | `/marketplace/cart/items` | read | `{ product_id, quantity }` | Upsert line → cart |
| PATCH | `/marketplace/cart/items/{product_id}` | read | `{ quantity }` (`0` removes) | Update qty → cart |
| DELETE | `/marketplace/cart/items/{product_id}` | read | — | Remove line → cart |
| DELETE | `/marketplace/cart` | read | — | Clear cart |
| POST | `/marketplace/checkout` | read | `{ phone, delivery_note?, idempotency_key }` | Pending order + `{ order_id, razorpay_order_id, razorpay_key_id, mock_mode, total_paise, … }` |
| POST | `/marketplace/checkout/verify` | read | `{ order_id, razorpay_payment_id, razorpay_order_id?, razorpay_signature?, payment_method? }` | Paid order; stock ↓; cart cleared |
| GET | `/marketplace/orders` | read | `limit`, `offset` | Buyer orders (excludes unpaid pending) |
| GET | `/marketplace/orders/{id}` | read | — | Buyer order detail |
| GET | `/marketplace/seller/products` | write+Advance | `limit`, `offset` | My listings |
| POST | `/marketplace/seller/products` | write+Advance | `{ name, category, price, unit, dealer_name, dealer_phone, description?, picture?, image_url?, stock_qty?, status? }` | Create listing |
| PATCH | `/marketplace/seller/products/{id}` | write+Advance | Partial product | Update listing |
| DELETE | `/marketplace/seller/products/{id}` | write+Advance | — | Soft-delete |
| GET | `/marketplace/seller/orders` | write+Advance | `limit`, `offset` | Orders containing my lines |
| PATCH | `/marketplace/seller/orders/{id}/status` | write+Advance | `{ status:"confirmed"\|"delivered" }` | Advance my line / order status |
| GET | `/marketplace/admin/products` | moderate | `status?`, `limit`, `offset` | All listings |
| POST | `/marketplace/admin/products/{id}/approve` | moderate | — | Set `active` |
| POST | `/marketplace/admin/products/{id}/reject` | moderate | — | Set `rejected` |

---

### 2.5 Admin directory & Mitra overview — `/admin`

| Method | Path | Access | Request / query | Response |
|--------|------|--------|-----------------|----------|
| GET | `/admin/dashboard` | admin, super_admin (`admin:mitra:read`) | `from_date?`, `to_date?`, `sales_limit?` (1–100, default 50) | `{ from_date, to_date, totals:{ farm_count, owner_count, sale_count, expense_count, income_inr, expenses_inr, profit_inr, to_receive_inr, to_pay_inr, units_sold }, farms:[{ unit_id, unit_name, farm_type, state, district, owner_user_id, owner_email, rollups..., sales:[{ id, invoice_no, sale_date, buyer, item, quantity, qty_unit, amount_inr, received_inr, balance_inr }] }] }` |
| GET | `/admin/users` | staff+ (`admin:users:read`) | `limit`, `offset` | `{ items:[AdminUserItem], total, limit, offset, has_more }` |
| POST | `/admin/users` | admin+ (`admin:users:manage`) | `{ email, password, first_name, last_name, phone, role:"admin"\|"staff" }` | OTP challenge `202` |
| POST | `/admin/users/verify` | admin+ | `{ otp_session_id, otp, purpose:"internal_signup" }` | `AdminUserItem` `201` |
| PATCH | `/admin/users/{user_id}` | admin+ | `{ is_active }` | `AdminUserItem` |
| DELETE | `/admin/users/{user_id}` | admin+ | — | `204` |

`AdminUserItem`: `{ user_id, email, role, first_name, last_name, phone, address_line1?, village_city?, tehsil?, district?, state?, pincode?, is_active, is_email_verified, created_at, last_login_at }`

---

### 2.6 Farm Mitra (owner) — `/mitra`

**Access:** `user` or `farm_owner` with `mitra:read|write|delete` **and** `mitra_purchased=true`.  
Staff/admin **cannot** use these (use `/admin/dashboard`).

#### Farm types (11)

`layer`, `broiler`, `pullet`, `breeder`, `hatchery`, `kadaknath`, `duck_layer`, `duck_meat`, `quail`, `turkey`, `desi`  
(All except `hatchery` support daily flock records.)

| Method | Path | Perm | Request / query | Response |
|--------|------|------|-----------------|----------|
| GET | `/mitra/farm-types` | read | — | `{ items:[{ value, supports_daily_records }], max_units_per_owner:10 }` |
| GET | `/mitra/dashboard` | read | `from_date?`, `to_date?`, `recent_limit?` | `{ from_date, to_date, totals:{ farm_count, sale_count, expense_count, income_inr, expenses_inr, profit_inr, to_receive_inr, to_pay_inr, units_sold }, farms:[{ unit_id, unit_name, farm_type, state, district, income_inr, expenses_inr, profit_inr, to_receive_inr, to_pay_inr, units_sold, sale_count, expense_count }], recent_sales:[{ id, unit_id, unit_name, farm_type, invoice_no, sale_date, buyer, item, quantity, qty_unit, amount_inr, received_inr, balance_inr }] }` |
| GET | `/mitra/units` | read | — | `{ items:[FarmUnit], total, max_units }` |
| GET | `/mitra/units/trash` | read | — | `{ items:[{ ...FarmUnit, deleted_at, restore_until }], restore_days }` |
| POST | `/mitra/units` | write | `{ name, farm_type, contact_phone, state, district, tehsil?, village_city?, pincode?, address_line1?, notes?, hatch_date?, birds_placed?, proprietor? }` | `FarmUnit` `201` |
| GET | `/mitra/units/{unit_id}` | read | — | `FarmUnit` |
| PATCH | `/mitra/units/{unit_id}` | write | Partial unit fields (not `farm_type`) | `FarmUnit` |
| DELETE | `/mitra/units/{unit_id}` | delete | — | Soft-delete `204` |
| POST | `/mitra/units/{unit_id}/restore` | write | — | Restored `FarmUnit` |
| DELETE | `/mitra/units/{unit_id}/purge` | delete | — | Hard delete `204` |
| GET | `/mitra/units/{unit_id}/daily-records` | read | `from_date?`, `to_date?`, `limit`, `offset` | `{ items:[{ id, unit_id, record_date, data, created_at, updated_at }], total, limit, offset }` |
| PUT | `/mitra/units/{unit_id}/daily-records` | write | `{ record_date, data:{...} }` | Daily record |
| PATCH | `/mitra/units/{unit_id}/daily-records/{record_id}` | write | `{ record_date?, data? }` | Daily record |
| DELETE | `/mitra/units/{unit_id}/daily-records/{record_id}` | delete | — | `204` |
| GET | `/mitra/units/{unit_id}/hatchery-batches` | read | `limit`, `offset` | `{ items:[...], total, limit, offset }` |
| POST | `/mitra/units/{unit_id}/hatchery-batches` | write | `{ batch_code?, ...batch fields }` | Batch `201` |
| PATCH | `/mitra/units/{unit_id}/hatchery-batches/{batch_id}` | write | Partial | Batch |
| DELETE | `/mitra/units/{unit_id}/hatchery-batches/{batch_id}` | delete | — | `204` |
| GET | `/mitra/units/{unit_id}/billing-settings` | read | — | GST/billing settings |
| PUT | `/mitra/units/{unit_id}/billing-settings` | write | Upsert settings body | Settings |
| GET | `/mitra/gst-rate-slabs` | read | — | `{ items:[...] }` |
| POST | `/mitra/gst-rate-slabs` | write | Create slab | Slab `201` |
| PATCH | `/mitra/gst-rate-slabs/{slab_id}` | write | Update | Slab |
| DELETE | `/mitra/gst-rate-slabs/{slab_id}` | delete | — | `204` |
| GET | `/mitra/units/{unit_id}/billing` | read | `from_date?`, `to_date?`, `limit`, `offset` | `{ items:[BillingSale], total, limit, offset }` |
| POST | `/mitra/units/{unit_id}/billing` | write | `{ invoice_no, sale_date, buyer, item, quantity, qty_unit, rate_inr, amount_inr?, pay_mode?, received_inr?, flock_batch_ref?, remarks?, invoice_kind?, hsn_sac?, buyer_gstin?, place_of_supply_state?, gst_rate_pct?, tax_inclusive? }` | `BillingSale` `201` |
| PATCH | `/mitra/units/{unit_id}/billing/{sale_id}` | write | Partial sale | `BillingSale` |
| DELETE | `/mitra/units/{unit_id}/billing/{sale_id}` | delete | — | `204` |
| GET | `/mitra/units/{unit_id}/expenses` | read | `from_date?`, `to_date?`, `limit`, `offset` | `{ items:[Expense], total, limit, offset }` |
| POST | `/mitra/units/{unit_id}/expenses` | write | `{ expense_date, supplier, category, description, amount_inr, bill_no?, flock_batch_ref?, paid_inr?, balance_inr?, remarks? }` | `Expense` `201` |
| PATCH | `/mitra/units/{unit_id}/expenses/{expense_id}` | write | Partial | `Expense` |
| DELETE | `/mitra/units/{unit_id}/expenses/{expense_id}` | delete | — | `204` |
| GET | `/mitra/units/{unit_id}/profit-summary` | read | `from_date?`, `to_date?`, `flock_batch_ref?` | `{ unit_id, unit_name, farm_type, flock_batch_ref, income_inr, expenses_inr, profit_inr, units_sold, profit_per_unit_inr, to_receive_inr, to_pay_inr }` |
| GET | `/mitra/units/{unit_id}/export` | read | `format=csv\|json`, `include_daily?` | File download (`Content-Disposition`) |

`FarmUnit` response: `{ id, name, farm_type, contact_phone, state, district, tehsil, village_city, pincode, address_line1, notes, hatch_date, birds_placed, proprietor, created_at, updated_at }`

`BillingSale` response also includes GST fields: `invoice_kind`, `hsn_sac`, `buyer_gstin`, `place_of_supply_state`, `supply_type`, `tax_inclusive`, `taxable_value_inr`, `gst_rate_pct`, `cgst_inr`, `sgst_inr`, `igst_inr`, `total_tax_inr`, …

---

### 2.7 Platform billing — `/billing`

| Method | Path | Access | Request / query | Response |
|--------|------|--------|-----------------|----------|
| GET | `/billing/plans` | Any JWT | — | `[{ id, code, name, description, price_paise, interval, trial_days, features }]` |
| POST | `/billing/checkout` | user, farm_owner | `{ plan_id, coupon_code?, renewal_mode?, idempotency_key }` | `{ order_id, total_paise, currency, razorpay_order_id, razorpay_key_id, mock_mode, expires_at, pricing }` |
| POST | `/billing/checkout/verify` | user, farm_owner | `{ order_id, razorpay_payment_id, razorpay_order_id?, razorpay_signature? }` | Verify / subscription result |
| GET | `/billing/subscription` | user, farm_owner | — | `{ id, status, renewal_mode, current_period_start, current_period_end, plan_id, cancel_at_period_end }` |
| POST | `/billing/leads/event` | user, farm_owner | `{ event_type, plan_id? }` | `204` |
| GET | `/billing/admin/plans` | admin+ | `limit`, `offset` | Admin plan list |
| POST | `/billing/admin/plans` | admin+ | `{ code, name, description?, price_paise, interval, trial_days?, features?, gateway_plan_id?, is_active? }` | Plan `201` |
| PATCH | `/billing/admin/plans/{plan_id}` | admin+ | Partial plan | Plan |
| GET | `/billing/admin/subscribers` | staff+ | `limit`, `offset` | `{ items, total, limit, offset }` |
| GET | `/billing/admin/leads` | staff+ | `limit`, `offset` | Lead list |
| GET | `/billing/admin/payments` | staff+ | `limit`, `offset` | Payment list |
| POST | `/billing/admin/coupons` | admin+ | `{ code, percent_off?, amount_off_paise?, max_redemptions?, valid_until?, is_active? }` | Coupon `201` |
| POST | `/billing/admin/users/{user_id}/checkout-discount` | admin+ | `{ percent_off, valid_until?, reason? }` | Discount `201` |
| POST | `/billing/admin/refund-requests` | staff+ | `{ payment_id, amount_paise, reason }` | Refund request `201` |
| GET | `/billing/admin/refund-requests` | staff+ | `limit`, `offset` | List |
| POST | `/billing/admin/refund-requests/{id}/approve` | admin+ | `{ assigned_executor_id, approval_note? }` | Updated request |
| POST | `/billing/admin/refund-requests/{id}/reject` | admin+ | `{ rejection_reason }` | Updated request |
| POST | `/billing/admin/refund-requests/{id}/execute` | staff+ | — | Execute refund |
| GET | `/billing/admin/settings/{key}` | admin+ | — | `{ key, value }` |
| PATCH | `/billing/admin/settings/{key}` | admin+ | `{ value: {} }` | `{ key, value }` |

### 2.8 Webhooks — `/webhooks` (public to gateway)

| Method | Path | Access | Request | Response |
|--------|------|--------|---------|----------|
| POST | `/webhooks/razorpay` | Razorpay signature | Raw body + `x-razorpay-signature` | `{ status: "accepted"\|"ignored" }` |

---

## 3. Quick view: which role uses which modules

| Role | Modules you call |
|------|------------------|
| **Public / guest** | Auth (signup/login/google/forgot), Geo |
| **user** | Auth, Profile, Market read, Marketplace buy (cart/checkout), Billing checkout, Mitra\* (if purchased) |
| **farm_owner** | Same as user + Marketplace sell (Advance plan) + full Mitra owner APIs (if purchased) |
| **farm_member** | Profile, Market read, Marketplace buy; sell if `marketplace:write` + Advance |
| **staff** | Profile, Market read + poultry admin, Marketplace moderate, Admin users list, Billing subscribers/leads/payments/refund request |
| **admin** | All staff + Admin users manage (staff only), Admin Mitra dashboard, Marketplace sell/moderate, Billing plans/coupons/discounts/settings/refund approve |
| **super_admin** | All admin + create `admin` role |

\* After merge, Mitra owner gate blocks staff/admin from `/mitra/*`.

---

## 4. Common error shape

```json
{
  "error": {
    "code": "permission_required",
    "message": "Missing permission"
  }
}
```

Frequent codes: `permission_required`, `role_forbidden`, `mitra_owner_only`, `mitra_not_purchased`, `mitra_unit_cap`, `advance_plan_required`, `insufficient_stock`, `cart_empty`, `payment_gateway_error`, `invalid_credentials`, `csrf_guard`, `missing_refresh`, `token_reuse_detected`, `session_revoked`.

---

## 5. Source of truth

- Routers: `app/modules/*/router.py`
- Permissions / roles: `scripts/seed_identity.py`
- Mitra owner gate: `app/modules/mitra/access.py`
- Live OpenAPI: `/docs` and `/openapi.json`

Generated from the codebase on the current branch (`feature/admin-directory-poultry-rates` + farm-mitra merge).
