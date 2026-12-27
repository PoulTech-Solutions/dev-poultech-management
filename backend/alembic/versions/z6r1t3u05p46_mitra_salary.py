"""mitra workers, monthly salaries and salary payments

Revision ID: z6r1t3u05p46
Revises: w1n6o8q50k91
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'z6r1t3u05p46'
down_revision: str | Sequence[str] | None = 'w1n6o8q50k91'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _base() -> list[sa.Column]:
    return [
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    ]


def _ref(name: str, target: str, ondelete: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.Uuid(), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable)


def _money(name: str) -> sa.Column:
    return sa.Column(name, sa.Numeric(12, 2), nullable=False)


def upgrade() -> None:
    op.create_table(
        'mitra_workers',
        *_base(),
        _ref('owner_user_id', 'users.id', 'CASCADE'),
        _ref('farm_id', 'mitra_farms.id', 'CASCADE'),
        _ref('unit_id', 'mitra_farm_units.id', 'SET NULL', nullable=True),
        sa.Column('name', sa.String(120), nullable=False),
        sa.Column('phone', sa.String(16)),
        sa.Column('role', sa.String(80)),
        _money('monthly_salary'),
        sa.Column('join_date', sa.Date(), nullable=False),
        sa.Column('left_date', sa.Date()),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_mitra_workers')),
        sa.CheckConstraint('monthly_salary > 0', name=op.f('ck_mitra_worker_salary_pos')),
    )
    op.create_index('ix_mitra_workers_owner_user_id', 'mitra_workers', ['owner_user_id'])
    op.create_index('ix_mitra_workers_farm_id', 'mitra_workers', ['farm_id'])
    op.create_table(
        'mitra_salaries',
        *_base(),
        _ref('worker_id', 'mitra_workers.id', 'CASCADE'),
        sa.Column('month', sa.Date(), nullable=False),
        _money('base_salary'),
        sa.Column('days_paid', sa.Numeric(4, 1), nullable=False),
        _money('earned_inr'),
        _money('bonus_inr'),
        _money('deduction_inr'),
        _money('advance_deducted_inr'),
        _money('net_payable_inr'),
        sa.Column('note', sa.String(500)),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_mitra_salaries')),
        sa.UniqueConstraint('worker_id', 'month', name='uq_mitra_salary_worker_month'),
        sa.CheckConstraint('net_payable_inr >= 0', name=op.f('ck_mitra_salary_net_nonneg')),
    )
    op.create_index('ix_mitra_salaries_worker_id', 'mitra_salaries', ['worker_id'])
    op.create_table(
        'mitra_salary_payments',
        *_base(),
        _ref('worker_id', 'mitra_workers.id', 'CASCADE'),
        _ref('salary_id', 'mitra_salaries.id', 'CASCADE', nullable=True),
        _money('amount_inr'),
        sa.Column('paid_on', sa.Date(), nullable=False),
        sa.Column('mode', sa.String(16), nullable=False),
        sa.Column('reference', sa.String(80)),
        sa.Column('note', sa.String(500)),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_mitra_salary_payments')),
        sa.CheckConstraint('amount_inr > 0', name=op.f('ck_mitra_salary_payment_pos')),
    )
    op.create_index('ix_mitra_salary_payments_worker_id', 'mitra_salary_payments', ['worker_id'])
    op.create_index('ix_mitra_salary_payments_salary_id', 'mitra_salary_payments', ['salary_id'])


def downgrade() -> None:
    op.drop_table('mitra_salary_payments')
    op.drop_table('mitra_salaries')
    op.drop_table('mitra_workers')
