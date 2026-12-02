# PoulTech / Farm Mitra — client trial access

Share this with testers. Environment: **Railway trial API** + your Expo/web build.

## API

| Item | Value |
|------|--------|
| Base URL | `https://api-production-5160c45e.up.railway.app` |
| Health | https://api-production-5160c45e.up.railway.app/health/live |
| Swagger | https://api-production-5160c45e.up.railway.app/docs |
| API prefix | `/api/v1` |
| Frontend env | `EXPO_PUBLIC_API_URL=https://api-production-5160c45e.up.railway.app/api/v1` |

OTP: demo accounts use `@poultech.dev` (not a real mailbox). After login/signup, open **Railway → api → Logs** and copy the 6-digit code from `===== DEV EMAIL`. Real Gmail OTPs may still arrive via Brevo when the API key/IP allowlist is healthy.

Payments: `RAZORPAY_MODE=mock` (no real charges).

---

## Demo accounts

Login = email + password, then **email OTP**.

| Role | Email | Password | What to test |
|------|--------|----------|----------------|
| Super admin | `superadmin@poultech.dev` | `Platform!Owner99` | Create admins, full platform |
| Admin | `admin@poultech.dev` | `Records!Update99` | Users, market rates, Mitra admin dashboard, billing plans |
| Staff | `staff@poultech.dev` | `Support!Team99` | Farmer directory (read) |
| Farm owner (Mitra unlocked) | `farmer@poultech.dev` | `Mitra!Demo99` | Farms, daily records, Mitra billing, egg rates |
| App user (not purchased) | `user@poultech.dev` | `Trial!Access99` | Locked Mitra → mock subscription checkout |

---

## Sample Mitra data (farm owner)

Owned by **Ramesh Patil** (`farmer@poultech.dev`):

| Farm | Type | Location |
|------|------|----------|
| Green Valley Layer Farm | Layer | Manjari, Pune, MH |
| Sunrise Broiler Shed | Broiler | Satara, MH |

Also seeded: recent daily records, sale `DEMO-INV-001`, expense `DEMO-BILL-FEED-01`.

Egg market: NECC rates synced for recent months (Pune and other zones).

---

## Subscription plans (mock)

| Code | Name | Price | Interval |
|------|------|--------|----------|
| `basic` | Basic | ₹999 | year |
| `advance` | Advance | ₹1,999 | year (7-day trial) |
| `monthly` | Monthly | ₹99 | month |

Mock checkout (as `user@poultech.dev` or farm owner):

1. `GET /api/v1/billing/plans`
2. `POST /api/v1/billing/checkout` with `plan_id` + `idempotency_key`
3. `POST /api/v1/billing/checkout/verify` with mock payment ids
4. Confirm `mitra_purchased` on `/api/v1/me`

---

## Suggested test paths

1. **Farm owner** — login → Mitra farms / records / egg dashboard  
2. **Admin** — login → admin dashboard, poultry rates, directory  
3. **Free user** — login → Mitra locked → buy monthly plan (mock) → Mitra unlocks  
4. **Staff** — login → limited directory access  

---

## Notes for client

- Do not use personal Gmail accounts for shared demos; use the `@poultech.dev` accounts above.  
- Access tokens expire in ~10 minutes; refresh cookie keeps the session if “remember me” is on.  
- Trial hosting credits are limited — treat this as a temporary demo URL.  
