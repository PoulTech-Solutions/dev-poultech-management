"""Close subscriptions whose paid period has ended."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.models.audit import AuditLog
from app.db.models.platform_billing import PlatformSubscription
from app.db.models.profile import UserProfile
from app.modules.platform_billing.constants import SubscriptionStatus

log = structlog.get_logger()

BATCH = 500


async def expire_subscriptions(
    db: AsyncSession, settings: Settings, *, user_id: uuid.UUID | None = None
) -> int:
    """Mark lapsed subscriptions expired and commit. Returns how many changed.

    Farm Mitra is open to everyone in Phase 1, so taking Mitra away when a plan lapses
    is behind `billing_revoke_access_on_expiry` (off by default).
    """
    now = datetime.now(UTC)
    stmt = (
        select(PlatformSubscription)
        .where(
            PlatformSubscription.status.in_([SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIALING]),
            PlatformSubscription.current_period_end.is_not(None),
            PlatformSubscription.current_period_end < now,
        )
        .order_by(PlatformSubscription.current_period_end)
        .limit(BATCH)
        .with_for_update(skip_locked=True)
    )
    if user_id is not None:
        stmt = stmt.where(PlatformSubscription.user_id == user_id)
    subs = list((await db.execute(stmt)).scalars())
    for sub in subs:
        sub.status = SubscriptionStatus.EXPIRED
        if settings.billing_revoke_access_on_expiry:
            profile = (
                await db.execute(select(UserProfile).where(UserProfile.user_id == sub.user_id))
            ).scalar_one_or_none()
            if profile is not None:
                profile.mitra_purchased = False
        db.add(
            AuditLog(
                actor_id=None,
                action='billing.subscription.expired',
                target_type='platform_subscription',
                target_id=str(sub.id),
                details={
                    'user_id': str(sub.user_id),
                    'period_end': sub.current_period_end.isoformat() if sub.current_period_end else None,
                },
            )
        )
    if subs:
        await db.commit()
        log.info('billing_subscriptions_expired', count=len(subs))
    return len(subs)
