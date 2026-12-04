from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.roles import Role
from app.db.models.users import User
from app.modules.market.raw_materials import RAW_MATERIALS
from app.tests.conftest import bearer, login, register_and_verify, tokens_email

pytestmark = pytest.mark.asyncio


async def test_raw_materials_require_auth(client: AsyncClient, seeded) -> None:
    response = await client.get('/api/v1/market/raw-materials')
    assert response.status_code == 401


async def test_farmer_reads_catalog_defaults(client: AsyncClient, seeded) -> None:
    await register_and_verify(client)
    tokens = await login(client, tokens_email(client))
    response = await client.get('/api/v1/market/raw-materials', headers=bearer(tokens))
    assert response.status_code == 200, response.text
    body = response.json()
    assert [group['id'] for group in body['groups']] == ['energy', 'fiber', 'protein']
    assert [item['id'] for item in body['items']] == [spec.code for spec in RAW_MATERIALS]
    maize = body['items'][0]
    assert maize == {
        'id': 'maize',
        'name': 'Maize',
        'group': 'energy',
        'price': '24.00',
        'unit': 'kg',
        'updated_at': None,
    }
    assert body['items'][6]['id'] == 'dorb'
    assert body['items'][6]['group'] == 'fiber'
    protein = [item['id'] for item in body['items'] if item['group'] == 'protein']
    assert 'gne' in protein
    assert 'gnc' in protein
    assert len(body['items']) == 22


async def test_farmer_cannot_publish_raw_material_rate(client: AsyncClient, seeded) -> None:
    await register_and_verify(client)
    tokens = await login(client, tokens_email(client))
    response = await client.put(
        '/api/v1/market/admin/raw-materials/maize',
        json={'price': '30.00'},
        headers=bearer(tokens),
    )
    assert response.status_code == 403
    assert response.json()['error']['code'] == 'permission_required'


@pytest.mark.parametrize('role_name', ['staff', 'admin', 'super_admin'])
async def test_rate_managers_publish_and_farmers_see_the_same_price(
    client: AsyncClient,
    seeded,
    db: AsyncSession,
    role_name: str,
) -> None:
    await register_and_verify(client)
    farmer_email = tokens_email(client)
    farmer_tokens = await login(client, farmer_email)

    staff_email = f'{role_name}.raw@example.com'
    await register_and_verify(client, email=staff_email)
    role = (await db.execute(select(Role).where(Role.name == role_name))).scalar_one()
    staff = (await db.execute(select(User).where(User.email == staff_email))).scalar_one()
    staff.role_id = role.id
    await db.commit()
    staff_tokens = await login(client, staff_email)

    published = await client.put(
        '/api/v1/market/admin/raw-materials/soya-doc',
        json={'price': '51.5'},
        headers=bearer(staff_tokens),
    )
    assert published.status_code == 200, published.text
    assert published.json()['id'] == 'soya-doc'
    assert published.json()['price'] == '51.50'
    assert published.json()['group'] == 'protein'
    assert published.json()['updated_at']

    seen = await client.get('/api/v1/market/raw-materials', headers=bearer(farmer_tokens))
    assert seen.status_code == 200, seen.text
    soya = next(item for item in seen.json()['items'] if item['id'] == 'soya-doc')
    assert soya['price'] == '51.50'
    maize = next(item for item in seen.json()['items'] if item['id'] == 'maize')
    assert maize['price'] == '24.00'


async def test_unknown_material_and_bad_price(client: AsyncClient, seeded, db: AsyncSession) -> None:
    await register_and_verify(client)
    email = tokens_email(client)
    role = (await db.execute(select(Role).where(Role.name == 'staff'))).scalar_one()
    user = (await db.execute(select(User).where(User.email == email))).scalar_one()
    user.role_id = role.id
    await db.commit()
    tokens = await login(client, email, confirm=True)

    missing = await client.put(
        '/api/v1/market/admin/raw-materials/energy-4',
        json={'price': '10.00'},
        headers=bearer(tokens),
    )
    assert missing.status_code == 404
    assert missing.json()['error']['code'] == 'raw_material_not_found'

    negative = await client.put(
        '/api/v1/market/admin/raw-materials/maize',
        json={'price': '-1'},
        headers=bearer(tokens),
    )
    assert negative.status_code == 422
