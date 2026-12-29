# India pincode reference (geo)

## Why

Egg rates need **pincode + state + district** on the profile. Free-text pincodes are easy to fake; the app should **pick from a validated list** backed by India Post data.

## Architecture (dynamic, no hardcoded city lists in the app)

| Piece | Role |
|-------|------|
| `geo_pincodes` | **One row per pincode** → canonical `state`, `district`, optional `tehsil` (India Post CSV import) |
| `geo_offices` | Post offices per pin (search by village/office name); **not** used to build tehsil dropdown noise |
| `GET /geo/states` | Distinct states from DB (junk labels removed, spelling merged by pin count) |
| `GET /geo/districts?state=` | Districts for that state (case-insensitive match on state name from picker) |
| `GET /geo/tehsils?state=&district=` | Tehsils from pin rows + office taluk only when pin tehsil is empty |
| `GET /geo/pincodes?state=&district=&tehsil=` | Pins for cascade (tehsil filter is case-insensitive) |
| `GET /geo/pincodes/search?q=411` | Prefix search, max 15 rows (JWT + rate limit) — typeahead only |
| `GET /geo/pincodes/{pincode}` | Single lookup (Redis cache, 24h default) |
| `PATCH /me/profile` | If `pincode` set and `GEO_PINCODE_STRICT=true`, pincode **must** exist; location **auto-filled** from master |

**Do not** ship the full ~165k pincode list to the mobile/web bundle. The client calls search after **3+ digits** (debounced).

Catalog list responses are cached in Redis (`geo:v2:catalog:*`); import/normalize scripts clear that cache.

## Data load (per environment — not baked into app code)

1. Migration creates tables; a **small dev seed** (metros) exists only for empty DB / tests.
2. **Every deploy / UAT / prod** should load the public India pincode CSV:

```powershell
cd dev-poultech-management\backend
docker compose exec api python -m scripts.cleanup_invalid_geo_states
docker compose exec api python -m scripts.import_india_pincodes
docker compose exec api python -m scripts.normalize_geo_catalog
```

Or one step: `docker compose exec api python -m scripts.bootstrap_dev --geo-cleanup --geo --geo-normalize`

Import is **idempotent** (upsert by pincode). State/district/tehsil per pin use the **most frequent** CSV row for that pin. Re-import yearly or when India Post updates; no daily cron.

## Environment

| Variable | Default | Meaning |
|----------|---------|---------|
| `GEO_PINCODE_STRICT` | `true` | Reject unknown pincodes on profile update |
| `GEO_PINCODE_SEARCH_MIN_DIGITS` | `3` | Min prefix length for search |
| `GEO_PINCODE_SEARCH_LIMIT` | `15` | Max autocomplete results |
| `GEO_PINCODE_CACHE_SECONDS` | `86400` | Redis TTL for `GET /geo/pincodes/{pincode}` |

If the table is **empty** and strict mode is on, profile pincode validation is **skipped** (logged warning) so local dev is not blocked until import runs.

## Frontend (next)

- Debounced search → show `label` (`411001 · Pune, Maharashtra`)
- On select → PATCH profile with `pincode` only; backend sets state/district/tehsil