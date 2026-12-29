"""Wallet ledger and Refer & Earn.

The balance is never stored: it is the sum of ledger entries, so it can always be
re-derived and audited. `WalletAccount` exists only as the row we lock (SELECT ... FOR
UPDATE) while a user's balance is read and changed, so two requests cannot both spend
the same rupees.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class WalletAccount(Base, TimestampMixin):
    __tablename__ = 'wallet_accounts'

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='CASCADE'), primary_key=True
    )


class WalletEntry(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """One credit (+) or debit (-) in paise.

    status:
      posted  - counts toward the balance
      pending - a hold for a checkout; counts as spent only while its order is still
                pending and not expired, so an abandoned checkout frees the money by itself
      void    - cancelled hold, never counts
    """

    __tablename__ = 'wallet_entries'

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True
    )
    amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    order_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey('platform_orders.id', ondelete='SET NULL'), index=True
    )
    referral_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey('referrals.id', ondelete='SET NULL'), index=True
    )
    # Business key that makes every automatic entry happen at most once.
    idempotency_key: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey('users.id', ondelete='SET NULL'))

    __table_args__ = (
        UniqueConstraint('idempotency_key', name='uq_wallet_entries_idempotency'),
        CheckConstraint('amount_paise <> 0', name='nonzero'),
        CheckConstraint("status IN ('posted','pending','void')", name='status'),
        Index('ix_wallet_entries_user_created', 'user_id', 'created_at'),
    )


class ReferralCode(Base, TimestampMixin):
    __tablename__ = 'referral_codes'

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='CASCADE'), primary_key=True
    )
    code: Mapped[str] = mapped_column(String(16), nullable=False)

    __table_args__ = (UniqueConstraint('code', name='uq_referral_codes_code'),)


class Referral(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Who invited whom. A user can be referred once, ever.

    status: pending (waiting for the first paid plan) -> rewarded -> reversed (refund)
    """

    __tablename__ = 'referrals'

    referrer_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True
    )
    referee_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='CASCADE'), nullable=False
    )
    code: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default='pending')
    rewarded_order_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey('platform_orders.id', ondelete='SET NULL')
    )
    rewarded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    referrer_reward_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default='0')
    referee_reward_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default='0')

    __table_args__ = (
        UniqueConstraint('referee_user_id', name='uq_referrals_referee'),
        CheckConstraint('referrer_user_id <> referee_user_id', name='not_self'),
        CheckConstraint("status IN ('pending','rewarded','reversed')", name='status'),
    )
