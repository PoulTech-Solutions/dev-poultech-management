"""wallet ledger and refer & earn

Revision ID: c1w2l3t4r5f6
Revises: b9m1e2r3g4h5
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'c1w2l3t4r5f6'
down_revision: str | Sequence[str] | None = 'b9m1e2r3g4h5'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    ]


def upgrade() -> None:
    op.add_column(
        'platform_orders',
        sa.Column('wallet_paise', sa.Integer(), server_default='0', nullable=False),
    )

    op.create_table(
        'wallet_accounts',
        sa.Column('user_id', sa.Uuid(), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ['user_id'], ['users.id'], ondelete='CASCADE', name=op.f('fk_wallet_accounts_user_id_users')
        ),
        sa.PrimaryKeyConstraint('user_id', name=op.f('pk_wallet_accounts')),
    )

    op.create_table(
        'referral_codes',
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('code', sa.String(16), nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ['user_id'], ['users.id'], ondelete='CASCADE', name=op.f('fk_referral_codes_user_id_users')
        ),
        sa.PrimaryKeyConstraint('user_id', name=op.f('pk_referral_codes')),
        sa.UniqueConstraint('code', name='uq_referral_codes_code'),
    )

    op.create_table(
        'referrals',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('referrer_user_id', sa.Uuid(), nullable=False),
        sa.Column('referee_user_id', sa.Uuid(), nullable=False),
        sa.Column('code', sa.String(16), nullable=False),
        sa.Column('status', sa.String(16), server_default='pending', nullable=False),
        sa.Column('rewarded_order_id', sa.Uuid(), nullable=True),
        sa.Column('rewarded_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('reversed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('referrer_reward_paise', sa.BigInteger(), server_default='0', nullable=False),
        sa.Column('referee_reward_paise', sa.BigInteger(), server_default='0', nullable=False),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ['referrer_user_id'],
            ['users.id'],
            ondelete='CASCADE',
            name=op.f('fk_referrals_referrer_user_id_users'),
        ),
        sa.ForeignKeyConstraint(
            ['referee_user_id'],
            ['users.id'],
            ondelete='CASCADE',
            name=op.f('fk_referrals_referee_user_id_users'),
        ),
        sa.ForeignKeyConstraint(
            ['rewarded_order_id'],
            ['platform_orders.id'],
            ondelete='SET NULL',
            name=op.f('fk_referrals_rewarded_order_id_platform_orders'),
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_referrals')),
        sa.UniqueConstraint('referee_user_id', name='uq_referrals_referee'),
        sa.CheckConstraint('referrer_user_id <> referee_user_id', name=op.f('ck_referrals_not_self')),
        sa.CheckConstraint("status IN ('pending','rewarded','reversed')", name=op.f('ck_referrals_status')),
    )
    op.create_index(op.f('ix_referrals_referrer_user_id'), 'referrals', ['referrer_user_id'])

    op.create_table(
        'wallet_entries',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('amount_paise', sa.BigInteger(), nullable=False),
        sa.Column('kind', sa.String(40), nullable=False),
        sa.Column('status', sa.String(16), nullable=False),
        sa.Column('order_id', sa.Uuid(), nullable=True),
        sa.Column('referral_id', sa.Uuid(), nullable=True),
        sa.Column('idempotency_key', sa.String(120), nullable=False),
        sa.Column('description', sa.String(255), nullable=False),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('created_by_id', sa.Uuid(), nullable=True),
        *_timestamps(),
        sa.ForeignKeyConstraint(
            ['user_id'], ['users.id'], ondelete='CASCADE', name=op.f('fk_wallet_entries_user_id_users')
        ),
        sa.ForeignKeyConstraint(
            ['order_id'],
            ['platform_orders.id'],
            ondelete='SET NULL',
            name=op.f('fk_wallet_entries_order_id_platform_orders'),
        ),
        sa.ForeignKeyConstraint(
            ['referral_id'],
            ['referrals.id'],
            ondelete='SET NULL',
            name=op.f('fk_wallet_entries_referral_id_referrals'),
        ),
        sa.ForeignKeyConstraint(
            ['created_by_id'],
            ['users.id'],
            ondelete='SET NULL',
            name=op.f('fk_wallet_entries_created_by_id_users'),
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_wallet_entries')),
        sa.UniqueConstraint('idempotency_key', name='uq_wallet_entries_idempotency'),
        sa.CheckConstraint('amount_paise <> 0', name=op.f('ck_wallet_entries_nonzero')),
        sa.CheckConstraint("status IN ('posted','pending','void')", name=op.f('ck_wallet_entries_status')),
    )
    op.create_index(op.f('ix_wallet_entries_user_id'), 'wallet_entries', ['user_id'])
    op.create_index(op.f('ix_wallet_entries_order_id'), 'wallet_entries', ['order_id'])
    op.create_index(op.f('ix_wallet_entries_referral_id'), 'wallet_entries', ['referral_id'])
    op.create_index('ix_wallet_entries_user_created', 'wallet_entries', ['user_id', 'created_at'])


def downgrade() -> None:
    op.drop_table('wallet_entries')
    op.drop_table('referrals')
    op.drop_table('referral_codes')
    op.drop_table('wallet_accounts')
    op.drop_column('platform_orders', 'wallet_paise')
