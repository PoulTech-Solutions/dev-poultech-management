# India pincode reference (geo)

## Why

Egg rates need **pincode + state + district** on the profile. Free-text pincodes are easy to fake; the app should **pick from a validated list** backed by India Post data.

## Architecture (fast, no full list in the app)

| Piece | Role |
|-------|------|
| `geo_pincodes` table | One row per pincode → canonical `state`, `district`, optional `tehsil` |
| `GET /geo/pincodes/search?q=411` | Prefix search, max 15 rows (JWT + rate limit) — typeahead only |
| `GET /geo/pincodes/{pincode}` | Single lookup (Redis cache, 24h default) |
| `PATCH /me/profile` | If `pincode` set and `GEO_PINCODE_STRICT=true`, pincode **must** exist; state/district **auto-filled** from master |

**Do not** ship the full ~165k pincode list to the mobile/web bundle. The client calls search after **3+ digits** (debounced).

## Data load

The whole of India ships with the code in `data/india_locations.csv.gz` (36 states/UTs,
628 districts, talukas, 19,097 pincodes, 154,753 post offices). On any database:

```powershell
cd backend
alembic upgrade head
python -m scripts.seed_locations
```

- Safe to repeat: rows are updated in place, nothing is deleted, location caches are cleared.
- `scripts/start.sh` runs it with `--if-needed` when the API starts, so a new or replaced
  Railway database fills itself. After changing the data file, run it without the flag.
- `geo_offices` has its own state/district because about 1,200 pincodes cross a district
  border; such a pincode is listed under each of its districts.

### Updating the data file

`python -m scripts.build_location_seed --csv data/all-india-pincode.csv` rebuilds it from a raw
India Post CSV that has a taluk column. Old names are mapped to current ones there.

Known limits of the current source: it predates recent district splits (for example Telangana
and Andhra Pradesh use the older, larger districts), 436 pincodes have no taluka, and three
pincodes with no state (509133, 782128, 794003) are left out.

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