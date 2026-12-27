"""Rebuild data/india_locations.csv.gz from the raw India Post directory CSV.

Only needed when a newer raw file is available; everyday use is scripts.seed_locations.

  python -m scripts.build_location_seed --csv data/all-india-pincode.csv

Cleans state / district / taluka names (old names -> current names, spelling variants
merged) and keeps one line per post office, so a pincode shared by two districts is
listed under both.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from scripts.seed_locations import COLUMNS, SEED_FILE

_BLANK = {'', 'na', 'n/a', 'nil', 'null', 'none'}

_STATES = {
    'andaman & nicobar islands': 'Andaman and Nicobar Islands',
    'chattisgarh': 'Chhattisgarh',
    'dadra & nagar haveli': 'Dadra and Nagar Haveli and Daman and Diu',
    'daman & diu': 'Dadra and Nagar Haveli and Daman and Diu',
    'jammu & kashmir': 'Jammu and Kashmir',
    'pondicherry': 'Puducherry',
}

# Current state -> {name in the raw file: current district name}. Renames only: districts
# split since the raw file was published need a newer source, except where _MOVED applies.
_DISTRICTS: dict[str, dict[str, str]] = {
    'Andhra Pradesh': {'Ananthapur': 'Anantapur', 'Cuddapah': 'YSR Kadapa'},
    'Assam': {'Marigaon': 'Morigaon', 'North Cachar Hills': 'Dima Hasao', 'Sibsagar': 'Sivasagar'},
    'Bihar': {'Aurangabad(BH)': 'Aurangabad', 'Kaimur (Bhabua)': 'Kaimur'},
    'Chhattisgarh': {
        'Bijapur(CGH)': 'Bijapur',
        'Bilaspur(CGH)': 'Bilaspur',
        'Janjgir-champa': 'Janjgir-Champa',
        'Kawardha': 'Kabirdham',
    },
    'Dadra and Nagar Haveli and Daman and Diu': {'Dadra & Nagar Haveli': 'Dadra and Nagar Haveli'},
    'Gujarat': {
        'Gandhi Nagar': 'Gandhinagar',
        'Mahesana': 'Mehsana',
        'Surendra Nagar': 'Surendranagar',
        'The Dangs': 'Dang',
    },
    'Haryana': {'Gurgaon': 'Gurugram', 'Yamuna Nagar': 'Yamunanagar'},
    'Himachal Pradesh': {
        'Bilaspur (HP)': 'Bilaspur',
        'Hamirpur(HP)': 'Hamirpur',
        'Lahul & Spiti': 'Lahaul and Spiti',
    },
    'Jammu and Kashmir': {'Bandipur': 'Bandipora'},
    'Jharkhand': {
        'Giridh': 'Giridih',
        'Hazaribag': 'Hazaribagh',
        'Palamau': 'Palamu',
        'Seraikela-kharsawan': 'Seraikela Kharsawan',
    },
    'Karnataka': {
        'Bangalore': 'Bengaluru Urban',
        'Bangalore Rural': 'Bengaluru Rural',
        'Belgaum': 'Belagavi',
        'Bellary': 'Ballari',
        'Bijapur(KAR)': 'Vijayapura',
        'Chamrajnagar': 'Chamarajanagar',
        'Chickmagalur': 'Chikkamagaluru',
        'Davangere': 'Davanagere',
        'Gulbarga': 'Kalaburagi',
        'Mysore': 'Mysuru',
        'Ramanagar': 'Ramanagara',
        'Shimoga': 'Shivamogga',
        'Tumkur': 'Tumakuru',
    },
    'Kerala': {'Kasargod': 'Kasaragod'},
    'Madhya Pradesh': {
        'East Nimar': 'Khandwa',
        'Hoshangabad': 'Narmadapuram',
        'West Nimar': 'Khargone',
    },
    'Maharashtra': {
        'Ahmed Nagar': 'Ahilyanagar',
        'Aurangabad': 'Chhatrapati Sambhajinagar',
        'Osmanabad': 'Dharashiv',
        'Raigarh(MH)': 'Raigad',
    },
    'Mizoram': {'Saiha': 'Siaha'},
    'Odisha': {
        'Baleswar': 'Balasore',
        'Jajapur': 'Jajpur',
        'Khorda': 'Khordha',
        'Sonapur': 'Subarnapur',
    },
    'Puducherry': {'Pondicherry': 'Puducherry'},
    'Punjab': {'Muktsar': 'Sri Muktsar Sahib', 'Ropar': 'Rupnagar'},
    'Rajasthan': {
        'Ganganagar': 'Sri Ganganagar',
        'Jalor': 'Jalore',
        'Jhujhunu': 'Jhunjhunu',
    },
    'Tamil Nadu': {'Tuticorin': 'Thoothukudi', 'Villupuram': 'Viluppuram'},
    'Telangana': {
        'K.V.Rangareddy': 'Rangareddy',
        'Karim Nagar': 'Karimnagar',
        'Mahabub Nagar': 'Mahabubnagar',
    },
    'Uttar Pradesh': {
        'Allahabad': 'Prayagraj',
        'Bagpat': 'Baghpat',
        'Faizabad': 'Ayodhya',
        'Jyotiba Phule Nagar': 'Amroha',
        'Kheri': 'Lakhimpur Kheri',
        'Sant Ravidas Nagar': 'Bhadohi',
    },
    'West Bengal': {
        'Darjiling': 'Darjeeling',
        'East Midnapore': 'Purba Medinipur',
        'Medinipur': 'Paschim Medinipur',
        'North Dinajpur': 'Uttar Dinajpur',
        'Puruliya': 'Purulia',
        'South Dinajpur': 'Dakshin Dinajpur',
        'West Midnapore': 'Paschim Medinipur',
    },
}

# Whole talukas that now belong to another district: (state, district) -> {taluka: district}.
_MOVED: dict[tuple[str, str], dict[str, str]] = {
    ('Maharashtra', 'Thane'): dict.fromkeys(
        ('Dahanu', 'Jawhar', 'Mokhada', 'Palghar', 'Talasari', 'Vasai', 'Vikramgad', 'Wada'), 'Palghar'
    ),
    ('Madhya Pradesh', 'Khandwa'): dict.fromkeys(('Burhanpur', 'Khaknar', 'Nepanagar'), 'Burhanpur'),
    ('Punjab', 'Rupnagar'): dict.fromkeys(('Kharar', 'S.A.S.Nagar (Mohali)'), 'Mohali'),
}

# Misspelt talukas seen in the raw file: (state, district) -> {raw: correct}.
_TALUKS: dict[tuple[str, str], dict[str, str]] = {
    ('Maharashtra', 'Pune'): {
        'Mawal': 'Maval',
        'Mulashi': 'Mulshi',
        'Pune': 'Pune City',
        'Purandhar': 'Purandar',
        'Shiurur': 'Shirur',
    },
    ('Maharashtra', 'Thane'): {'Bassein': 'Vasai', 'Vada': 'Wada', 'Wade': 'Wada'},
    ('Maharashtra', 'Mumbai'): {'Borivlai East': 'Borivali East', 'Kandivlai West': 'Kandivali West'},
}


def _clean(value: str | None) -> str:
    text = ' '.join((value or '').split())
    return '' if text.lower() in _BLANK else text


def _title(text: str) -> str:
    return text.title() if text.isupper() or text.islower() else text


def _state(raw: str) -> str:
    return _STATES.get(raw.lower(), _title(raw))


def _merge_key(name: str) -> str:
    return re.sub(r'[^a-z0-9]', '', name.lower())


def build(raw_rows: list[dict[str, str]]) -> tuple[list[tuple[str, ...]], set[str]]:
    """Return (sorted seed rows, pincodes skipped because the source has no state)."""
    rows: list[list[str]] = []
    all_pins: set[str] = set()
    for raw in raw_rows:
        pin = _clean(raw['pincode'])
        if not re.fullmatch(r'[1-9][0-9]{5}', pin):
            continue
        all_pins.add(pin)
        state = _clean(raw['statename'])
        district = _clean(raw['Districtname'])
        office = _clean(raw['officename'])
        if not state or not district or not office:
            continue
        state = _state(state)
        if state == 'Jammu and Kashmir' and district in {'Leh', 'Kargil'}:
            state = 'Ladakh'
        district = _DISTRICTS.get(state, {}).get(district, district)
        taluk = _title(_clean(raw['Taluk']))
        if sum(ch.isalpha() for ch in taluk) < 2:
            taluk = ''
        taluk = _TALUKS.get((state, district), {}).get(taluk, taluk)
        district = _MOVED.get((state, district), {}).get(taluk, district)
        rows.append([pin, state, district, taluk, office, _clean(raw['officeType'])[:20]])

    # "K.V. Nagar" / "K V Nagar" / "KV nagar" in one district -> the most used spelling.
    spellings: dict[tuple[str, str, str], Counter[str]] = defaultdict(Counter)
    for _, state, district, taluk, _, _ in rows:
        if taluk:
            spellings[(state, district, _merge_key(taluk))][taluk] += 1
    per_pin: dict[tuple[str, str, str], Counter[str]] = defaultdict(Counter)
    for row in rows:
        if row[3]:
            options = spellings[(row[1], row[2], _merge_key(row[3]))]
            row[3] = min(options, key=lambda name: (-options[name], name))
            per_pin[(row[0], row[1], row[2])][row[3]] += 1

    seen: set[tuple[str, str]] = set()
    out: list[tuple[str, ...]] = []
    for row in sorted(rows):
        if not row[3]:
            # Office without a taluka: use the one its pincode mostly has in that district.
            options = per_pin.get((row[0], row[1], row[2]))
            if options:
                row[3] = min(options, key=lambda name: (-options[name], name))
        key = (row[0], row[4].lower())
        if key not in seen:
            seen.add(key)
            out.append(tuple(row))
    out.sort()
    return out, all_pins - {row[0] for row in out}


def main() -> None:
    parser = argparse.ArgumentParser(description='Rebuild the bundled location seed file')
    parser.add_argument('--csv', type=Path, required=True, help='Raw India Post CSV with taluk column')
    args = parser.parse_args()
    with args.csv.open(encoding='utf-8-sig', newline='') as handle:
        rows, skipped = build(list(csv.DictReader(handle)))
    text = io.StringIO()
    writer = csv.writer(text, lineterminator='\n')
    writer.writerow(COLUMNS)
    writer.writerows(rows)
    # Fixed timestamp: the same input always gives the same bytes, so git diffs stay honest.
    SEED_FILE.parent.mkdir(exist_ok=True)
    SEED_FILE.write_bytes(gzip.compress(text.getvalue().encode('utf-8'), 9, mtime=0))
    print(f'Wrote {SEED_FILE.name}: {len(rows)} offices, {len({r[0] for r in rows})} pincodes')
    if skipped:
        print(f'Skipped (no state in source): {", ".join(sorted(skipped))}', file=sys.stderr)


if __name__ == '__main__':
    main()
