"""Farm-count limit that comes with a subscription plan."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.mitra import MitraFarm
from app.db.models.platform_billing import PlatformPlan, PlatformSubscription


def plan_farm_limit(features: dict | None) -> int | None:
    """None means unlimited (plans made before farm limits existed)."""
    value = (features or {}).get('farm_limit')
    return value if isinstance(value, int) and value > 0 else None


def plan_discount_percent(features: dict | None) -> int:
    value = (features or {}).get('discount_percent')
    return value if isinstance(value, int) and 0 < value <= 100 else 0


async def count_owner_farms(db: AsyncSession, user_id: uuid.UUID) -> int:
    stmt = (
        select(func.count())
        .select_from(MitraFarm)
        .where(MitraFarm.owner_user_id == user_id, MitraFarm.deleted_at.is_(None))
    )
    return int((await db.execute(stmt)).scalar_one())


async def owner_farm_limit(db: AsyncSession, user_id: uuid.UUID) -> int | None:
    """Limit from the owner's latest subscription; None when they have none."""
    stmt = (
        select(PlatformPlan.features)
        .join(PlatformSubscription, PlatformSubscription.plan_id == PlatformPlan.id)
        .where(PlatformSubscription.user_id == user_id)
        .order_by(PlatformSubscription.created_at.desc())
        .limit(1)
    )
    return plan_farm_limit((await db.execute(stmt)).scalar_one_or_none())
