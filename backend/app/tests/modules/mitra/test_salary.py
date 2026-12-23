from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from httpx import AsyncClient

from app.modules.mitra.salary_service import earned_salary, payable_days
from app.tests.conftest import bearer, login, register_and_verify, tokens_email
from app.tests.modules.mitra.payloads import LAYER_UNIT_CREATE

D = Decimal


def test_payable_days_for_join_and_leave_inside_a_month() -> None:
    jun = date(2026, 6, 1)
    assert payable_days(date(2026, 1, 1), None, jun) == 30
    assert payable_days(date(2026, 6, 21), None, jun) == 10
    assert payable_days(date(2026, 1, 1), date(2026, 6, 10), jun) == 10
    assert payable_days(date(2026, 6, 5), date(2026, 6, 5), jun) == 1
    assert payable_days(date(2026, 7, 1), None, jun) == 0
    assert payable_days(date(2026, 1, 1), date(2026, 5, 31), jun) == 0


def test_earned_salary_is_prorated_and_rounded() -> None:
    assert earned_salary(D('15000'), D('30'), date(2026, 6, 1)) == D('15000.00')
    assert earned_salary(D('10000'), D('10'), date(2026, 7, 1)) == D('3225.81')
    assert earned_salary(D('15000'), D('0'), date(2026, 6, 1)) == D('0.00')


async def test_salary_flow_and_dependencies(client: AsyncClient, seeded) -> None:
    await register_and_verify(client)
    auth = bearer(await login(client, tokens_email(client)))
    unit = (
        await client.post(
            '/api/v1/mitra/units',
            headers=auth,
            json={**LAYER_UNIT_CREATE, 'name': 'Pay Farm', 'contact_phone': '9876504444'},
        )
    ).json()
    farm = f'/api/v1/mitra/farms/{unit["farm_id"]}'
    today = date.today()
    this_month = today.replace(day=1)
    last_end = this_month - timedelta(days=1)
    month = f'{last_end:%Y-%m}'
    join = last_end.replace(day=1)

    made = await client.post(
        f'{farm}/workers',
        headers=auth,
        json={'name': 'Ramu', 'unit_id': unit['id'], 'monthly_salary': '12000', 'join_date': str(join)},
    )
    assert made.status_code == 201, made.text
    worker = f'{farm}/workers/{made.json()["id"]}'
    assert made.json()['unit_name'] == 'Shed 1'

    def pay(kind: str, amount: str, **extra):
        body = {'kind': kind, 'amount_inr': amount, 'paid_on': str(today), **extra}
        return client.post(f'{worker}/payments', headers=auth, json=body)

    # Salary cannot be paid before it is made, nor made for a future or pre-joining month.
    assert (await pay('salary', '100', month=month)).status_code == 400
    future = f'{this_month + timedelta(days=40):%Y-%m}'
    assert (await client.put(f'{worker}/salaries/{future}', headers=auth, json={})).status_code == 400
    early = f'{join - timedelta(days=1):%Y-%m}'
    assert (await client.put(f'{worker}/salaries/{early}', headers=auth, json={})).status_code == 400

    advance = await pay('advance', '2000')
    assert advance.status_code == 201, advance.text
    over = await client.put(f'{worker}/salaries/{month}', headers=auth, json={'advance_deducted_inr': '2001'})
    assert over.status_code == 400
    negative = await client.put(f'{worker}/salaries/{month}', headers=auth, json={'deduction_inr': '99999'})
    assert negative.status_code == 400

    saved = await client.put(
        f'{worker}/salaries/{month}',
        headers=auth,
        json={'bonus_inr': '500', 'deduction_inr': '100', 'advance_deducted_inr': '2000'},
    )
    assert saved.status_code == 200, saved.text
    assert D(saved.json()['net_payable_inr']) == D('10400')  # 12000 + 500 - 100 - 2000

    # An advance already cut from a salary cannot be removed.
    used = await client.delete(f'{worker}/payments/{advance.json()["id"]}', headers=auth)
    assert used.status_code == 409

    part = await pay('salary', '4000', month=month)
    assert part.status_code == 201
    assert (await pay('salary', '6400.01', month=month)).status_code == 400  # overpay
    tomorrow = await client.post(
        f'{worker}/payments',
        headers=auth,
        json={'kind': 'advance', 'amount_inr': '1', 'paid_on': str(today + timedelta(days=1))},
    )
    assert tomorrow.status_code == 400

    # A later raise does not change the month already made.
    assert (await client.patch(worker, headers=auth, json={'monthly_salary': '20000'})).status_code == 200
    again = await client.put(
        f'{worker}/salaries/{month}', headers=auth, json={'advance_deducted_inr': '2000'}
    )
    assert D(again.json()['base_salary']) == D('12000')
    assert again.json()['status'] == 'partial'
    # Cannot cut the net below what is already paid, or delete a paid month or a worker with history.
    low = await client.put(f'{worker}/salaries/{month}', headers=auth, json={'days_paid': '1'})
    assert low.status_code == 409
    assert (await client.delete(f'{worker}/salaries/{month}', headers=auth)).status_code == 409
    assert (await client.delete(worker, headers=auth)).status_code == 409
    # Leaving date may not cut off days already counted.
    cut = await client.patch(worker, headers=auth, json={'left_date': str(join)})
    assert cut.status_code == 409

    sheet = (await client.get(f'{farm}/payroll', headers=auth, params={'month': month})).json()
    assert D(sheet['total_net_inr']) == D('10000')
    assert D(sheet['total_balance_inr']) == D('6000')
    assert D(sheet['total_advance_outstanding_inr']) == D('0')

    expense = await client.post(
        f'/api/v1/mitra/units/{unit["id"]}/expenses',
        headers=auth,
        json={
            'expense_date': str(today),
            'supplier': 'MSEB',
            'category': 'Electricity',
            'description': 'Bill',
            'amount_inr': '1500',
            'paid_inr': '500',
        },
    )
    assert expense.status_code == 201, expense.text
    spend = (
        await client.get(
            f'{farm}/spend', headers=auth, params={'from_date': str(today), 'to_date': str(today)}
        )
    ).json()
    assert D(spend['expenses_total_inr']) == D('1500')
    assert D(spend['expenses_unpaid_inr']) == D('1000')
    assert D(spend['salary_paid_inr']) == D('4000')
    assert D(spend['advance_paid_inr']) == D('2000')
    assert D(spend['total_inr']) == D('7500')


async def test_worker_shed_must_belong_to_farm(client: AsyncClient, seeded) -> None:
    await register_and_verify(client)
    auth = bearer(await login(client, tokens_email(client)))
    unit = (
        await client.post(
            '/api/v1/mitra/units',
            headers=auth,
            json={**LAYER_UNIT_CREATE, 'name': 'Shed Check', 'contact_phone': '9876505555'},
        )
    ).json()
    bad = await client.post(
        f'/api/v1/mitra/farms/{unit["farm_id"]}/workers',
        headers=auth,
        json={
            'name': 'X',
            'unit_id': '00000000-0000-0000-0000-000000000001',
            'monthly_salary': '1000',
            'join_date': '2026-01-01',
        },
    )
    assert bad.status_code == 400
