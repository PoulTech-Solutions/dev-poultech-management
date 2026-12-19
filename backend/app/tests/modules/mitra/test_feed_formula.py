from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from httpx import AsyncClient

from app.modules.mitra.feed_formula import compute_formula, formula_for_day, shed_feed_cost
from app.tests.conftest import bearer, register_and_verify
from app.tests.modules.mitra.payloads import LAYER_UNIT_CREATE

# Notebook page: raw materials (kg x Rs/kg) and medicines (gm, Rs/kg).
_RAW = [
    {'name': 'Maize', 'quantity': '550', 'rate_inr': '24'},  # 13200
    {'name': 'Jowar', 'quantity': '300', 'rate_inr': '23'},  # 6900
    {'name': 'Blank row', 'quantity': '0', 'rate_inr': '99'},  # ignored
]
_MEDS = [
    {'name': 'Toxin binder', 'quantity': '500', 'rate_inr': '200'},  # 0.5 kg -> 100
    {'name': 'Vitamin premix', 'quantity': '1000', 'rate_inr': '150'},  # 1 kg -> 150
]
# A=850 kg, B=1.5 kg, C=20100, D=250 -> total 851.5 kg, Rs 20350, (C+D)/(A+B)
_RATE = Decimal('23.8990')


def test_compute_formula_a_b_c_d() -> None:
    t = compute_formula(_RAW, _MEDS)
    assert t.raw_kg == Decimal('850.000')  # A
    assert t.medicine_kg == Decimal('1.500')  # B
    assert t.raw_value_inr == Decimal('20100.00')  # C
    assert t.medicine_value_inr == Decimal('250.00')  # D
    assert t.total_kg == Decimal('851.500')  # A + B
    assert t.total_value_inr == Decimal('20350.00')  # C + D
    assert t.rate_per_kg_inr == _RATE
    assert len(t.raw_lines) == 2
    assert [m.value_inr for m in t.medicine_lines] == [Decimal('100.00'), Decimal('150.00')]


def test_compute_formula_without_medicines() -> None:
    t = compute_formula(_RAW)
    assert t.medicine_kg == Decimal('0.000')
    assert t.total_value_inr == Decimal('20100.00')
    assert t.rate_per_kg_inr == Decimal('23.6471')  # 20100 / 850


@dataclass
class _F:
    effective_from: date
    rate_per_kg_inr: Decimal


def test_formula_for_day_uses_latest_on_or_before() -> None:
    old = _F(date(2026, 1, 1), Decimal('25'))
    new = _F(date(2026, 1, 10), Decimal('28'))
    assert formula_for_day([new, old], date(2025, 12, 31)) is None
    assert formula_for_day([new, old], date(2026, 1, 9)) is old
    assert formula_for_day([new, old], date(2026, 1, 10)) is new


def test_shed_feed_cost_keeps_old_rate_for_old_days() -> None:
    formulas = [_F(date(2026, 1, 1), Decimal('25')), _F(date(2026, 1, 3), Decimal('30'))]
    records = [
        (date(2025, 12, 31), {'feed_kg': 100}),  # before any formula
        (date(2026, 1, 1), {'feed_kg': 100}),  # 2500
        (date(2026, 1, 2), {'feed_kg': 110}),  # 2750
        (date(2026, 1, 3), {'feed_kg': 120}),  # 3600
        (date(2026, 1, 4), {'mortality': 2}),  # no feed
        (date(2026, 1, 5), {'feed_hens_kg': 40, 'feed_cocks_kg': 5}),  # 1350
    ]
    cost = shed_feed_cost(records, formulas, from_date=date(2025, 12, 31), to_date=date(2026, 1, 5))
    assert cost.feed_kg == Decimal('475.000')
    assert cost.cost_inr == Decimal('10200.00')
    assert cost.days_with_feed == 5
    assert cost.days_without_formula == 1


async def _login(client: AsyncClient) -> dict:
    from app.tests.conftest import login, tokens_email

    await register_and_verify(client)
    return await login(client, tokens_email(client))


async def test_feed_formula_is_per_shed(client: AsyncClient, seeded) -> None:
    tokens = await _login(client)
    auth = bearer(tokens)
    unit = await client.post(
        '/api/v1/mitra/units',
        headers=auth,
        json={**LAYER_UNIT_CREATE, 'name': 'Feed Farm', 'contact_phone': '9876502222'},
    )
    assert unit.status_code == 201, unit.text
    farm_id = unit.json()['farm_id']
    shed1 = unit.json()['id']
    shed2_resp = await client.post(
        f'/api/v1/mitra/farms/{farm_id}/sheds',
        headers=auth,
        json={'farm_type': 'layer', 'birds_placed': 3000, 'hatch_date': '2026-01-01'},
    )
    assert shed2_resp.status_code == 201, shed2_resp.text
    shed2 = shed2_resp.json()['id']

    base1 = f'/api/v1/mitra/units/{shed1}/feed-formulas'
    created = await client.post(
        base1,
        headers=auth,
        json={'effective_from': '2026-01-10', 'raw_materials': _RAW, 'medicines': _MEDS},
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert Decimal(body['raw_kg']) == Decimal('850')
    assert Decimal(body['medicine_kg']) == Decimal('1.5')
    assert Decimal(body['raw_value_inr']) == Decimal('20100')
    assert Decimal(body['medicine_value_inr']) == Decimal('250')
    assert Decimal(body['total_kg']) == Decimal('851.5')
    assert Decimal(body['total_value_inr']) == Decimal('20350')
    assert Decimal(body['rate_per_kg_inr']) == _RATE
    assert len(body['raw_materials']) == 2

    dup = await client.post(base1, headers=auth, json={'effective_from': '2026-01-10', 'raw_materials': _RAW})
    assert dup.status_code == 409
    empty = await client.post(
        base1,
        headers=auth,
        json={
            'effective_from': '2026-01-11',
            'raw_materials': [{'name': 'Maize', 'quantity': 0, 'rate_inr': 24}],
        },
    )
    assert empty.status_code in (400, 422)

    # Shed 2 has its own (empty) formula list: shed 1's formula does not leak across.
    other = await client.get(f'/api/v1/mitra/units/{shed2}/feed-formulas', headers=auth)
    assert other.json()['total'] == 0
    assert (await client.get(base1, headers=auth)).json()['total'] == 1

    for shed, kg in ((shed1, 500), (shed2, 300)):
        rec = await client.put(
            f'/api/v1/mitra/units/{shed}/daily-records',
            headers=auth,
            json={'record_date': '2026-01-15', 'data': {'mortality': 0, 'feed_kg': kg}},
        )
        assert rec.status_code == 200, rec.text

    cost1 = await client.get(
        f'/api/v1/mitra/units/{shed1}/feed-cost', headers=auth, params={'from_date': '2026-01-15'}
    )
    assert cost1.status_code == 200, cost1.text
    c1 = cost1.json()
    assert Decimal(c1['feed_rate_per_kg_inr']) == _RATE
    assert Decimal(c1['feed_kg']) == Decimal('500')
    assert Decimal(c1['feed_cost_inr']) == Decimal('11949.50')  # 500 x 23.8990

    cost2 = await client.get(
        f'/api/v1/mitra/units/{shed2}/feed-cost', headers=auth, params={'from_date': '2026-01-15'}
    )
    c2 = cost2.json()
    assert c2['feed_rate_per_kg_inr'] is None  # shed 2 has no formula yet
    assert Decimal(c2['feed_kg']) == Decimal('300')
    assert Decimal(c2['feed_cost_inr']) == Decimal('0')
    assert c2['days_without_formula'] == 1

    # Edit medicines only: raw materials are kept.
    formula_id = body['id']
    patched = await client.patch(f'{base1}/{formula_id}', headers=auth, json={'medicines': []})
    assert patched.status_code == 200, patched.text
    assert Decimal(patched.json()['medicine_value_inr']) == Decimal('0')
    assert Decimal(patched.json()['raw_value_inr']) == Decimal('20100')
    assert Decimal(patched.json()['rate_per_kg_inr']) == Decimal('23.6471')

    deleted = await client.delete(f'{base1}/{formula_id}', headers=auth)
    assert deleted.status_code == 204
    assert (await client.get(base1, headers=auth)).json()['total'] == 0


async def test_feed_formula_unknown_shed_is_404(client: AsyncClient, seeded) -> None:
    tokens = await _login(client)
    missing = await client.get(
        '/api/v1/mitra/units/00000000-0000-0000-0000-000000000001/feed-formulas',
        headers=bearer(tokens),
    )
    assert missing.status_code == 404
