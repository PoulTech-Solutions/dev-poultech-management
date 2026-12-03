"""Idempotent seed: platform marketplace catalogue from demo products.

Run after migrations and identity seed:
    docker compose exec api python -m scripts.seed_marketplace
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import structlog
from sqlalchemy import select

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.db.models.marketplace import MarketplaceProduct
from app.db.session import SessionLocal
from app.modules.marketplace.constants import ProductStatus, StockStatus, inr_to_paise

log = structlog.get_logger()

# Mirrors dev-frontend/utils/demoData.ts DEMO_PRODUCTS (platform catalogue).
DEMO_CATALOGUE: list[dict[str, object]] = [
    {
        'seed_key': 'starter-chicks',
        'name': 'Day-old Broiler Chicks',
        'category': 'Chicks',
        'description': 'Healthy, vaccinated chicks from a trusted hatchery.',
        'price': 42,
        'unit': 'per chick',
        'rating': '4.8',
        'picture': 'chicken',
        'dealer_name': 'Sunrise Hatchery',
        'dealer_phone': '9876501101',
        'stock_qty': 500,
    },
    {
        'seed_key': 'layer-chicks',
        'name': 'Day-old Layer Chicks',
        'category': 'Chicks',
        'description': 'Strong layer chicks for long production cycles.',
        'price': 48,
        'unit': 'per chick',
        'rating': '4.7',
        'picture': 'bird',
        'dealer_name': 'Green Hatch Partners',
        'dealer_phone': '9876501105',
        'stock_qty': 400,
    },
    {
        'seed_key': 'layer-feed',
        'name': 'Layer Feed · 50 kg',
        'category': 'Feed',
        'description': 'Balanced nutrition for healthy laying flocks.',
        'price': 1480,
        'unit': 'per bag',
        'rating': '4.7',
        'picture': 'sack',
        'dealer_name': 'Pune Feed Traders',
        'dealer_phone': '9876501102',
        'stock_qty': 200,
    },
    {
        'seed_key': 'broiler-feed',
        'name': 'Broiler Starter Feed · 50 kg',
        'category': 'Feed',
        'description': 'Starter feed formulated for early flock growth.',
        'price': 1625,
        'unit': 'per bag',
        'rating': '4.6',
        'picture': 'wheat',
        'dealer_name': 'Nashik Grain House',
        'dealer_phone': '9876501103',
        'stock_qty': 180,
    },
    {
        'seed_key': 'grower-feed',
        'name': 'Grower Feed · 50 kg',
        'category': 'Feed',
        'description': 'Grower mash for uniform body weight gain.',
        'price': 1550,
        'unit': 'per bag',
        'rating': '4.5',
        'picture': 'grain',
        'dealer_name': 'Pune Feed Traders',
        'dealer_phone': '9876501102',
        'stock_qty': 160,
    },
    {
        'seed_key': 'drinkers',
        'name': 'Automatic Poultry Drinker',
        'category': 'Equipment',
        'description': 'Easy-clean drinker for poultry sheds.',
        'price': 320,
        'unit': 'each',
        'rating': '4.5',
        'picture': 'water',
        'dealer_name': 'Farm Equip Desk',
        'dealer_phone': '9876501104',
        'stock_qty': 90,
    },
    {
        'seed_key': 'feeders',
        'name': 'Tube Feeder 10 kg',
        'category': 'Equipment',
        'description': 'Durable hanging feeder for chicks and growers.',
        'price': 280,
        'unit': 'each',
        'rating': '4.4',
        'picture': 'sack',
        'dealer_name': 'Farm Equip Desk',
        'dealer_phone': '9876501104',
        'stock_qty': 110,
    },
    {
        'seed_key': 'vaccination-kit',
        'name': 'Basic Vaccination Kit',
        'category': 'Equipment',
        'description': 'Farm kit for routine flock vaccination days.',
        'price': 890,
        'unit': 'per kit',
        'rating': '4.6',
        'picture': 'syringe',
        'dealer_name': 'Vet Supply Co',
        'dealer_phone': '9876501106',
        'stock_qty': 75,
    },
]


async def seed() -> None:
    created = 0
    skipped = 0
    async with SessionLocal() as db:
        for item in DEMO_CATALOGUE:
            name = str(item['name'])
            dealer = str(item['dealer_name'])
            existing = (
                await db.execute(
                    select(MarketplaceProduct.id).where(
                        MarketplaceProduct.name == name,
                        MarketplaceProduct.dealer_name == dealer,
                        MarketplaceProduct.seller_user_id.is_(None),
                        MarketplaceProduct.deleted_at.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                skipped += 1
                continue
            qty = int(item['stock_qty'])
            db.add(
                MarketplaceProduct(
                    seller_user_id=None,
                    name=name,
                    category=str(item['category']),
                    description=str(item['description']),
                    price_paise=inr_to_paise(float(item['price'])),
                    unit=str(item['unit']),
                    picture_key=str(item['picture']),
                    image_url=None,
                    stock_qty=qty,
                    stock_status=(
                        StockStatus.OUT_OF_STOCK
                        if qty <= 0
                        else StockStatus.LIMITED
                        if qty <= 10
                        else StockStatus.IN_STOCK
                    ),
                    rating=str(item['rating']),
                    dealer_name=dealer,
                    dealer_phone=str(item['dealer_phone']),
                    status=ProductStatus.ACTIVE,
                )
            )
            created += 1
        await db.commit()
    log.info('marketplace_seed_done', created=created, skipped=skipped)


def main() -> None:
    asyncio.run(seed())


if __name__ == '__main__':
    main()
