"""Idempotent client-demo data for Railway / trial environments.

Creates named demo accounts, Mitra farm units, a few daily records,
and sample sale/expense rows so testers can explore the app with real data.

Run after seed_identity + _ensure_dev_users + _seed_billing_plans:
  PYTHONPATH=. python scripts/_seed_client_demo.py
"""

from __future__ import annotations

import asyncio
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from sqlalchemy import select

from app.core.security import hash_password, password_policy_errors
from app.db.models.mitra import MitraBillingSale, MitraDailyRecord, MitraExpense, MitraFarmUnit
from app.db.models.profile import UserProfile
from app.db.models.roles import Role
from app.db.models.users import User
from app.db.session import SessionLocal
from app.modules.mitra.constants import FarmUnitType

# Client-facing demo accounts (passwords shared in docs/CLIENT_TRIAL_GUIDE.md).
DEMO_USERS = [
    {
        'email': 'farmer@poultech.dev',
        'password': 'Mitra!Demo99',
        'role': 'farm_owner',
        'first_name': 'Ramesh',
        'last_name': 'Patil',
        'phone': '+919876501101',
        'mitra_purchased': True,
    },
    {
        'email': 'user@poultech.dev',
        'password': 'Trial!Access99',
        'role': 'user',
        'first_name': 'Priya',
        'last_name': 'Deshmukh',
        'phone': '+919876501102',
        'mitra_purchased': False,
    },
]

FARMS = [
    {
        'key': 'green-valley-layer',
        'name': 'Green Valley Layer Farm',
        'farm_type': FarmUnitType.LAYER.value,
        'contact_phone': '+919876501101',
        'state': 'Maharashtra',
        'district': 'Pune',
        'tehsil': 'Haveli',
        'village_city': 'Manjari',
        'pincode': '412307',
        'address_line1': 'Survey No. 42, Solapur Road',
        'notes': 'Client demo — layer unit',
        'proprietor': 'Ramesh Patil',
        'birds_placed': 5000,
        'hatch_date': date.today() - timedelta(days=180),
    },
    {
        'key': 'sunrise-broiler',
        'name': 'Sunrise Broiler Shed',
        'farm_type': FarmUnitType.BROILER.value,
        'contact_phone': '+919876501101',
        'state': 'Maharashtra',
        'district': 'Satara',
        'tehsil': 'Satara',
        'village_city': 'Satara',
        'pincode': '415001',
        'address_line1': 'Near NH-48, Shed B',
        'notes': 'Client demo — broiler unit',
        'proprietor': 'Ramesh Patil',
        'birds_placed': 3200,
        'hatch_date': date.today() - timedelta(days=28),
    },
]


async def _upsert_user(db, spec: dict) -> User:
    role = (await db.execute(select(Role).where(Role.name == spec['role']))).scalar_one()
    email = spec['email'].lower()
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    errors = password_policy_errors(spec['password'], email)
    if errors:
        raise RuntimeError(f'{email}: ' + '; '.join(errors))
    if user is None:
        user = User(
            email=email,
            password_hash=hash_password(spec['password']),
            role_id=role.id,
            is_active=True,
            is_email_verified=True,
        )
        db.add(user)
        await db.flush()
        print(f'created user {email} → {spec["role"]}')
    else:
        user.role_id = role.id
        user.is_active = True
        user.is_email_verified = True
        user.deleted_at = None
        user.password_hash = hash_password(spec['password'])
        print(f'updated user {email} → {spec["role"]}')

    profile = (
        await db.execute(select(UserProfile).where(UserProfile.user_id == user.id))
    ).scalar_one_or_none()
    if profile is None:
        db.add(
            UserProfile(
                user_id=user.id,
                first_name=spec['first_name'],
                last_name=spec['last_name'],
                phone_e164=spec['phone'],
                mitra_purchased=bool(spec['mitra_purchased']),
                is_profile_complete=True,
                state='Maharashtra',
                district='Pune',
            )
        )
    else:
        profile.first_name = spec['first_name']
        profile.last_name = spec['last_name']
        profile.phone_e164 = spec['phone']
        profile.mitra_purchased = bool(spec['mitra_purchased'])
        profile.is_profile_complete = True
    await db.flush()
    return user


async def _ensure_farm(db, owner: User, spec: dict) -> MitraFarmUnit:
    existing = (
        await db.execute(
            select(MitraFarmUnit).where(
                MitraFarmUnit.owner_user_id == owner.id,
                MitraFarmUnit.name == spec['name'],
                MitraFarmUnit.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        print(f'skip farm {spec["name"]} (exists)')
        return existing
    unit = MitraFarmUnit(
        owner_user_id=owner.id,
        name=spec['name'],
        farm_type=spec['farm_type'],
        contact_phone=spec['contact_phone'],
        state=spec['state'],
        district=spec['district'],
        tehsil=spec['tehsil'],
        village_city=spec['village_city'],
        pincode=spec['pincode'],
        address_line1=spec['address_line1'],
        notes=spec['notes'],
        proprietor=spec['proprietor'],
        birds_placed=spec['birds_placed'],
        hatch_date=spec['hatch_date'],
    )
    db.add(unit)
    await db.flush()
    print(f'created farm {spec["name"]} ({spec["farm_type"]})')
    return unit


async def _ensure_daily(db, unit: MitraFarmUnit, record_date: date, data: dict) -> None:
    row = (
        await db.execute(
            select(MitraDailyRecord).where(
                MitraDailyRecord.unit_id == unit.id,
                MitraDailyRecord.record_date == record_date,
            )
        )
    ).scalar_one_or_none()
    if row is not None:
        return
    db.add(MitraDailyRecord(unit_id=unit.id, record_date=record_date, data=data))
    print(f'  daily {unit.name} @ {record_date}')


async def _ensure_sale_expense(db, layer: MitraFarmUnit, broiler: MitraFarmUnit) -> None:
    sale_exists = (
        await db.execute(
            select(MitraBillingSale).where(
                MitraBillingSale.unit_id == layer.id,
                MitraBillingSale.invoice_no == 'DEMO-INV-001',
            )
        )
    ).scalar_one_or_none()
    if sale_exists is None:
        amount = Decimal('18500.00')
        db.add(
            MitraBillingSale(
                unit_id=layer.id,
                invoice_no='DEMO-INV-001',
                sale_date=date.today() - timedelta(days=2),
                buyer='Pune Fresh Traders',
                item='Table eggs (trays)',
                quantity=Decimal('100'),
                qty_unit='tray',
                rate_inr=Decimal('185.00'),
                amount_inr=amount,
                pay_mode='upi',
                received_inr=amount,
                balance_inr=Decimal('0'),
                remarks='Client demo sale',
                invoice_kind='receipt',
                supply_type='exempt',
            )
        )
        print('created demo sale DEMO-INV-001')

    exp_exists = (
        await db.execute(
            select(MitraExpense).where(
                MitraExpense.unit_id == broiler.id,
                MitraExpense.bill_no == 'DEMO-BILL-FEED-01',
            )
        )
    ).scalar_one_or_none()
    if exp_exists is None:
        amt = Decimal('42000.00')
        db.add(
            MitraExpense(
                unit_id=broiler.id,
                expense_date=date.today() - timedelta(days=5),
                bill_no='DEMO-BILL-FEED-01',
                supplier='Maharashtra Agro Feeds',
                category='feed',
                description='Broiler starter / grower feed (2 MT)',
                amount_inr=amt,
                paid_inr=amt,
                balance_inr=Decimal('0'),
                remarks='Client demo expense',
            )
        )
        print('created demo expense DEMO-BILL-FEED-01')


async def main() -> int:
    async with SessionLocal() as db:
        farmer = None
        for spec in DEMO_USERS:
            user = await _upsert_user(db, spec)
            if spec['role'] == 'farm_owner':
                farmer = user
        if farmer is None:
            print('farm_owner missing', file=sys.stderr)
            return 1

        units = []
        for farm in FARMS:
            units.append(await _ensure_farm(db, farmer, farm))
        layer, broiler = units[0], units[1]

        today = date.today()
        for i in range(3):
            d = today - timedelta(days=i)
            await _ensure_daily(
                db,
                layer,
                d,
                {
                    'age_days': 180 + i,
                    'opening_birds': 4920,
                    'mortality': 2,
                    'closing_birds': 4918,
                    'feed_kg': 480.0,
                    'egg_numbers': 4200 - i * 40,
                    'egg_trays': 140.0,
                    'lay_percent': 85.0,
                    'broken_eggs': 12,
                },
            )
            await _ensure_daily(
                db,
                broiler,
                d,
                {
                    'age_days': 28 + i,
                    'opening_birds': 3100,
                    'mortality': 3,
                    'closing_birds': 3097,
                    'feed_kg': 310.0,
                    'avg_weight_kg': 1.35 + i * 0.05,
                    'fcr': 1.55,
                },
            )

        await _ensure_sale_expense(db, layer, broiler)
        await db.commit()
    print('client demo seed complete')
    return 0


if __name__ == '__main__':
    raise SystemExit(asyncio.run(main()))
