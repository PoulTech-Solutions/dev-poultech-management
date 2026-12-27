from __future__ import annotations

import pytest
from httpx import AsyncClient
from scripts.build_location_seed import build
from scripts.seed_locations import load_offices, pincodes_from_offices, write_locations
from sqlalchemy import text

from app.tests.conftest import bearer, login, register_and_verify, tokens_email

API = '/api/v1/geo'
# A border pincode: two offices in Pune, one in Raigad.
OFFICES = [
    ('410401', 'Maharashtra', 'Pune', 'Maval', 'Lonavala S.O', 'S.O'),
    ('410401', 'Maharashtra', 'Pune', 'Maval', 'Khandala B.O', 'B.O'),
    ('410401', 'Maharashtra', 'Raigad', 'Khalapur', 'Border B.O', 'B.O'),
]


async def _seed(test_engine, offices) -> None:
    async with test_engine.begin() as conn:
        await write_locations(conn, offices, pincodes_from_offices(offices))


async def _names(client: AsyncClient, path: str, **params: str) -> list[str]:
    resp = await client.get(f'{API}/{path}', params=params)
    assert resp.status_code == 200, resp.text
    return [item['name'] for item in resp.json()['items']]


def test_bundled_file_covers_india() -> None:
    offices = load_offices()
    pins = pincodes_from_offices(offices)
    assert len({o[1] for o in offices}) == 36
    assert len({(o[1], o[2]) for o in offices}) > 600
    assert len(pins) > 19_000
    taluks: dict[tuple, set[str]] = {}
    for pin, state, district, taluk, _, _ in offices:
        if taluk:
            taluks.setdefault((state, district, taluk), set()).add(pin)
    # The app asks for 80 pincodes per taluka; none may be cut off.
    assert max(len(v) for v in taluks.values()) <= 80


def test_build_cleans_names() -> None:
    def raw(pin, office, taluk, district, state):
        return {
            'pincode': pin,
            'officename': office,
            'Taluk': taluk,
            'Districtname': district,
            'statename': state,
            'officeType': 'B.O',
        }

    rows, skipped = build(
        [
            raw('122001', 'A B.O', 'GURGAON', 'Gurgaon', 'HARYANA'),
            raw('122001', 'B B.O', 'NA', 'Gurgaon', 'HARYANA'),
            raw('401404', 'C B.O', 'Palghar', 'Thane', 'MAHARASHTRA'),
            raw('194101', 'D S.O', 'Leh', 'Leh', 'JAMMU & KASHMIR'),
            raw('509133', 'E B.O', 'NA', 'NULL', 'NULL'),
        ]
    )
    assert [r[:4] for r in rows] == [
        ('122001', 'Haryana', 'Gurugram', 'Gurgaon'),
        ('122001', 'Haryana', 'Gurugram', 'Gurgaon'),
        ('194101', 'Ladakh', 'Leh', 'Leh'),
        ('401404', 'Maharashtra', 'Palghar', 'Palghar'),
    ]
    assert skipped == {'509133'}


@pytest.mark.asyncio
async def test_border_pincode_is_listed_under_both_districts(client: AsyncClient, test_engine) -> None:
    await _seed(test_engine, OFFICES)
    assert 'Raigad' in await _names(client, 'districts', state='Maharashtra')
    assert await _names(client, 'tehsils', state='Maharashtra', district='Raigad') == ['Khalapur']
    assert 'Khalapur' not in await _names(client, 'tehsils', state='Maharashtra', district='Pune')

    resp = await client.get(
        f'{API}/pincodes', params={'state': 'Maharashtra', 'district': 'Raigad', 'tehsil': 'Khalapur'}
    )
    item = resp.json()['items'][0]
    assert (item['pincode'], item['district'], item['tehsil']) == ('410401', 'Raigad', 'Khalapur')


@pytest.mark.asyncio
async def test_seed_twice_updates_in_place(db, test_engine) -> None:
    await _seed(test_engine, OFFICES)
    await _seed(test_engine, [(*OFFICES[0][:3], 'Mulshi', *OFFICES[0][4:]), *OFFICES[1:]])
    rows = (
        await db.execute(text("SELECT name, taluk FROM geo_offices WHERE pincode = '410401' ORDER BY name"))
    ).all()
    assert [tuple(r) for r in rows] == [
        ('Border B.O', 'Khalapur'),
        ('Khandala B.O', 'Maval'),
        ('Lonavala S.O', 'Mulshi'),
    ]


@pytest.mark.asyncio
async def test_profile_keeps_chosen_district_of_border_pincode(
    client: AsyncClient, seeded, test_engine
) -> None:
    await _seed(test_engine, OFFICES)
    await register_and_verify(client)
    headers = bearer(await login(client, tokens_email(client)))
    chosen = {'pincode': '410401', 'state': 'Maharashtra', 'district': 'Raigad', 'tehsil': 'Khalapur'}
    data = (await client.patch('/api/v1/me/profile', headers=headers, json=chosen)).json()
    assert (data['district'], data['tehsil']) == ('Raigad', 'Khalapur')

    wrong = {**chosen, 'district': 'Nagpur', 'tehsil': None}
    data = (await client.patch('/api/v1/me/profile', headers=headers, json=wrong)).json()
    assert data['district'] == 'Pune'
