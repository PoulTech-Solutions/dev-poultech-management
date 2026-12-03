from __future__ import annotations

from httpx import AsyncClient

from app.modules.mitra.constants import MAX_FARM_UNITS_PER_OWNER
from app.tests.conftest import bearer, register_and_verify

_UNIT = {
    'name': 'Shwet Kamal Layer',
    'farm_type': 'layer',
    'contact_phone': '9876501234',
    'state': 'Maharashtra',
    'district': 'Pune',
    'village_city': 'Shivajinagar',
    'pincode': '411001',
}


async def _login(client: AsyncClient) -> dict:
    from app.tests.conftest import login, tokens_email

    await register_and_verify(client)
    return await login(client, tokens_email(client))


async def test_mitra_unit_crud_and_isolation(client: AsyncClient, seeded) -> None:
    tokens_a = await _login(client)
    create = await client.post('/api/v1/mitra/units', headers=bearer(tokens_a), json=_UNIT)
    assert create.status_code == 201, create.text
    unit_id = create.json()['id']
    farm_id = create.json()['farm_id']
    assert create.json()['name'] == 'Shed 1'

    farms = await client.get('/api/v1/mitra/farms', headers=bearer(tokens_a))
    assert farms.status_code == 200
    assert farms.json()['total'] == 1
    assert farms.json()['items'][0]['name'] == _UNIT['name']
    assert farms.json()['items'][0]['id'] == farm_id
    assert farms.json()['items'][0]['shed_count'] == 1

    listed = await client.get('/api/v1/mitra/units', headers=bearer(tokens_a))
    assert listed.status_code == 200
    assert listed.json()['total'] == 1

    # Shed names are server-assigned — name is not an updatable field.
    patched = await client.patch(
        f'/api/v1/mitra/units/{unit_id}',
        headers=bearer(tokens_a),
        json={'name': 'Renamed Shed A'},
    )
    assert patched.status_code == 422

    birds = await client.patch(
        f'/api/v1/mitra/units/{unit_id}',
        headers=bearer(tokens_a),
        json={'birds_placed': 500},
    )
    assert birds.status_code == 200
    assert birds.json()['name'] == 'Shed 1'
    assert birds.json()['birds_placed'] == 500

    shed2 = await client.post(
        f'/api/v1/mitra/farms/{farm_id}/sheds',
        headers=bearer(tokens_a),
        json={'farm_type': 'broiler', 'birds_placed': 200},
    )
    assert shed2.status_code == 201, shed2.text
    assert shed2.json()['name'] == 'Shed 2'
    assert shed2.json()['farm_id'] == farm_id

    tokens_b = await _login(client)
    foreign = await client.get(f'/api/v1/mitra/units/{unit_id}', headers=bearer(tokens_b))
    assert foreign.status_code == 404


async def test_mitra_daily_record_upsert(client: AsyncClient, seeded) -> None:
    tokens = await _login(client)
    unit = await client.post('/api/v1/mitra/units', headers=bearer(tokens), json=_UNIT)
    unit_id = unit.json()['id']
    body = {'record_date': '2026-01-15', 'data': {'mortality': 2, 'egg_numbers': 1200}}
    path = f'/api/v1/mitra/units/{unit_id}/daily-records'
    saved = await client.put(path, headers=bearer(tokens), json=body)
    assert saved.status_code == 200, saved.text
    assert saved.json()['data']['egg_numbers'] == 1200

    again = await client.put(
        f'/api/v1/mitra/units/{unit_id}/daily-records',
        headers=bearer(tokens),
        json={'record_date': '2026-01-15', 'data': {'mortality': 3}},
    )
    assert again.status_code == 200
    assert again.json()['data']['mortality'] == 3

    listed = await client.get(f'/api/v1/mitra/units/{unit_id}/daily-records', headers=bearer(tokens))
    assert listed.json()['total'] == 1


async def test_mitra_hatchery_batches_not_daily(client: AsyncClient, seeded) -> None:
    tokens = await _login(client)
    payload = {**_UNIT, 'name': 'Central Hatch', 'farm_type': 'hatchery'}
    unit = await client.post('/api/v1/mitra/units', headers=bearer(tokens), json=payload)
    unit_id = unit.json()['id']
    bad_daily = await client.put(
        f'/api/v1/mitra/units/{unit_id}/daily-records',
        headers=bearer(tokens),
        json={'record_date': '2026-01-01', 'data': {}},
    )
    assert bad_daily.status_code == 400

    batch = await client.post(
        f'/api/v1/mitra/units/{unit_id}/hatchery-batches',
        headers=bearer(tokens),
        json={'data': {'batch_code': 'B-001', 'eggs_set': 5000}},
    )
    assert batch.status_code == 201, batch.text
    assert batch.json()['batch_code'] == 'B-001'


async def test_mitra_unit_cap(client: AsyncClient, seeded) -> None:
    tokens = await _login(client)
    for i in range(MAX_FARM_UNITS_PER_OWNER):
        resp = await client.post(
            '/api/v1/mitra/units',
            headers=bearer(tokens),
            json={**_UNIT, 'name': f'Shed {i}', 'contact_phone': f'9876501{i:03d}'},
        )
        assert resp.status_code == 201, resp.text
    blocked = await client.post(
        '/api/v1/mitra/units',
        headers=bearer(tokens),
        json={**_UNIT, 'name': 'One too many'},
    )
    assert blocked.status_code == 409
    assert blocked.json()['error']['code'] == 'mitra_unit_cap'


async def test_mitra_requires_auth(client: AsyncClient, seeded) -> None:
    resp = await client.get('/api/v1/mitra/units')
    assert resp.status_code == 401


async def test_me_lists_mitra_permissions_for_farmer(client: AsyncClient, seeded) -> None:
    tokens = await _login(client)
    me = await client.get('/api/v1/me', headers=bearer(tokens))
    assert me.status_code == 200, me.text
    perms = me.json().get('permissions') or []
    assert 'mitra:read' in perms
    assert 'mitra:write' in perms
    assert 'mitra:delete' in perms
    assert me.json().get('mitra_purchased') is True


async def test_mitra_farm_types_catalog(client: AsyncClient, seeded) -> None:
    tokens = await _login(client)
    resp = await client.get('/api/v1/mitra/farm-types', headers=bearer(tokens))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body['max_units_per_owner'] == MAX_FARM_UNITS_PER_OWNER
    values = {row['value'] for row in body['items']}
    assert values == {
        'layer',
        'broiler',
        'pullet',
        'breeder',
        'hatchery',
        'kadaknath',
        'duck_layer',
        'duck_meat',
        'quail',
        'turkey',
        'desi',
    }
    hatchery = next(row for row in body['items'] if row['value'] == 'hatchery')
    assert hatchery['supports_daily_records'] is False
    layer = next(row for row in body['items'] if row['value'] == 'layer')
    assert layer['supports_daily_records'] is True


async def test_mitra_admin_cannot_list_units(client: AsyncClient, seeded, db) -> None:
    from sqlalchemy import select

    from app.db.models.roles import Role
    from app.db.models.users import User
    from app.tests.conftest import register_and_verify, relogin, tokens_email

    await register_and_verify(client)
    email = tokens_email(client)
    role = (await db.execute(select(Role).where(Role.name == 'admin'))).scalar_one()
    user = (await db.execute(select(User).where(User.email == email))).scalar_one()
    user.role_id = role.id
    await db.commit()
    admin_tokens = await relogin(client, email)
    resp = await client.get('/api/v1/mitra/units', headers=bearer(admin_tokens))
    assert resp.status_code == 403
    assert resp.json()['error']['code'] == 'mitra_owner_only'


async def test_mitra_farm_types_forbidden_without_read(client: AsyncClient, seeded, db) -> None:
    from sqlalchemy import select

    from app.db.models.roles import Role
    from app.db.models.users import User
    from app.tests.conftest import register_and_verify, relogin, tokens_email

    await register_and_verify(client)
    email = tokens_email(client)
    role = (await db.execute(select(Role).where(Role.name == 'staff'))).scalar_one()
    user = (await db.execute(select(User).where(User.email == email))).scalar_one()
    user.role_id = role.id
    await db.commit()
    staff_tokens = await relogin(client, email)
    resp = await client.get('/api/v1/mitra/farm-types', headers=bearer(staff_tokens))
    assert resp.status_code == 403
    assert resp.json()['error']['code'] == 'mitra_owner_only'


async def test_mitra_soft_delete_and_restore(client: AsyncClient, seeded) -> None:
    tokens = await _login(client)
    create = await client.post('/api/v1/mitra/units', headers=bearer(tokens), json=_UNIT)
    unit_id = create.json()['id']
    deleted = await client.delete(f'/api/v1/mitra/units/{unit_id}', headers=bearer(tokens))
    assert deleted.status_code == 204
    listed = await client.get('/api/v1/mitra/units', headers=bearer(tokens))
    assert listed.json()['total'] == 0
    trash = await client.get('/api/v1/mitra/units/trash', headers=bearer(tokens))
    assert trash.status_code == 200
    assert len(trash.json()['items']) == 1
    assert trash.json()['restore_days'] == 30
    restored = await client.post(f'/api/v1/mitra/units/{unit_id}/restore', headers=bearer(tokens))
    assert restored.status_code == 200, restored.text
    assert restored.json()['id'] == unit_id
    listed2 = await client.get('/api/v1/mitra/units', headers=bearer(tokens))
    assert listed2.json()['total'] == 1
    ghost = await client.get(f'/api/v1/mitra/units/{unit_id}', headers=bearer(tokens))
    assert ghost.status_code == 200


async def test_mitra_soft_delete_and_purge(client: AsyncClient, seeded) -> None:
    tokens = await _login(client)
    create = await client.post('/api/v1/mitra/units', headers=bearer(tokens), json=_UNIT)
    unit_id = create.json()['id']
    assert (await client.delete(f'/api/v1/mitra/units/{unit_id}', headers=bearer(tokens))).status_code == 204
    purged = await client.delete(f'/api/v1/mitra/units/{unit_id}/purge', headers=bearer(tokens))
    assert purged.status_code == 204, purged.text
    trash = await client.get('/api/v1/mitra/units/trash', headers=bearer(tokens))
    assert trash.json()['items'] == []
    assert (await client.get(f'/api/v1/mitra/units/{unit_id}', headers=bearer(tokens))).status_code == 404


async def test_mitra_invalid_daily_payload(client: AsyncClient, seeded) -> None:
    tokens = await _login(client)
    unit = await client.post('/api/v1/mitra/units', headers=bearer(tokens), json=_UNIT)
    unit_id = unit.json()['id']
    bad = await client.put(
        f'/api/v1/mitra/units/{unit_id}/daily-records',
        headers=bearer(tokens),
        json={'record_date': '2026-02-01', 'data': {'unknown_field': 1}},
    )
    assert bad.status_code == 400
    assert bad.json()['error']['code'] == 'mitra_record_invalid'


async def test_mitra_daily_list_pagination_and_date_range(client: AsyncClient, seeded) -> None:
    tokens = await _login(client)
    unit = await client.post('/api/v1/mitra/units', headers=bearer(tokens), json=_UNIT)
    unit_id = unit.json()['id']
    base = f'/api/v1/mitra/units/{unit_id}/daily-records'
    for day in ('2026-03-01', '2026-03-02', '2026-03-03'):
        assert (
            await client.put(
                base, headers=bearer(tokens), json={'record_date': day, 'data': {'mortality': 0}}
            )
        ).status_code == 200
    page = await client.get(base, headers=bearer(tokens), params={'limit': 2, 'offset': 0})
    assert page.status_code == 200
    body = page.json()
    assert body['total'] == 3
    assert body['limit'] == 2
    assert len(body['items']) == 2

    bad_range = await client.get(
        base,
        headers=bearer(tokens),
        params={'from_date': '2026-03-10', 'to_date': '2026-03-01'},
    )
    assert bad_range.status_code == 400
    assert bad_range.json()['error']['code'] == 'mitra_invalid_date_range'
