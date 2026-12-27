# India pincode reference (geo)

## Why

Egg rates need **pincode + state + district** on the profile. Free-text pincodes are easy to fake; the app should **pick from a validated list** backed by India Post data.

## Architecture (dynamic, no hardcoded city lists in the app)

| Piece | Role |
|-------|------|
| `geo_pincodes` | **One row per pincode** → canonical `state`, `district`, optional `tehsil` (majority vote from offices at seed time) |
| `geo_offices` | Post offices per pin (search by village/office name); **state + district** on each row for ~1,200 border pincodes |
| `GET /geo/states` | Distinct states from DB (junk labels removed, spelling merged by pin count) |
| `GET /geo/districts?state=` | Districts for that state (pin + office districts, case-insensitive state) |
| `GET /geo/tehsils?state=&district=` | Tehsils from pin rows + office taluk only when pin tehsil is empty |
| `GET /geo/pincodes?state=&district=&tehsil=` | Pins for cascade (includes border offices in that district) |
| `GET /geo/pincodes/search?q=411` | Prefix search, max 15 rows (JWT + rate limit) — typeahead only |
| `GET /geo/pincodes/{pincode}` | Single lookup (Redis cache, 24h default) |
| `PATCH /me/profile` | If `pincode` set and `GEO_PINCODE_STRICT=true`, pincode **must** exist; location **auto-filled** from master |

**Do not** ship the full ~165k pincode list to the mobile/web bundle. The client calls search after **3+ digits** (debounced).

Catalog list responses are cached in Redis (`geo:v2:catalog:*`); seed/import/normalize scripts clear that cache.

## Data load (local Docker — pick one primary path)

### Recommended: bundled gzip (fast, repeatable)

All-India data ships in `data/india_locations.csv.gz` (36 states/UTs, 600+ districts, talukas, ~19k pincodes, ~155k offices).

```powershell
cd dev-poultech-management\backend
docker compose exec api alembic upgrade head
docker compose exec api python -m scripts.seed_locations
docker compose exec api python -m scripts.normalize_geo_catalog
```

- **Idempotent**: upserts in place; clears geo Redis catalog cache when rows change.
- **`--if-needed`**: skip when row counts match the bundle (good for dev bootstrap on an already-seeded DB).
- **`geo_offices.state` / `district`**: border pincodes appear under each district that has a post office there.

Rebuild the gzip from a raw India Post CSV (with taluk column):

```powershell
python -m scripts.build_location_seed --csv data/all-india-pincode.csv
```

Known limits: source predates some district splits (Telangana/AP older districts), some pins lack taluka; invalid state rows (e.g. 509133) are dropped at build time.

### Alternate: live public CSV import (no large file in git)

```powershell
docker compose exec api python -m scripts.cleanup_invalid_geo_states
docker compose exec api python -m scripts.import_india_pincodes
docker compose exec api python -m scripts.normalize_geo_catalog
```

Or one step: `docker compose exec api python -m scripts.bootstrap_dev --geo-cleanup --geo --geo-normalize`

Import is **idempotent** (upsert by pincode). Re-import when India Post updates the CSV.

### Dev bootstrap

`bootstrap_dev` runs `seed_identity` by default. Use **`--geo-seed`** (gzip + `--if-needed`) for daily local stacks, or **`--geo`** for network CSV import. **`--all`** enables geo-seed + NECC + marketplace (not full CSV import).

## Environment

| Variable | Default | Meaning |
|----------|---------|---------|
| `GEO_PINCODE_STRICT` | `true` | Reject unknown pincodes on profile update |
| `GEO_PINCODE_SEARCH_MIN_DIGITS` | `3` | Min prefix length for search |
| `GEO_PINCODE_SEARCH_LIMIT` | `15` | Max autocomplete results |
| `GEO_PINCODE_CACHE_SECONDS` | `86400` | Redis TTL for `GET /geo/pincodes/{pincode}` |

If the table is **empty** and strict mode is on, profile pincode validation is **skipped** (logged warning) so local dev is not blocked until seed/import runs.

## Frontend (next)

- Debounced search → show `label` (`411001 · Pune, Maharashtra`)
- On select → PATCH profile with `pincode` only; backend sets state/district/tehsil