"""mitra feed formulas (per-shed feed formulation and feed cost)

Revision ID: w1n6o8q50k91
Revises: y5q0s2t94o35
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'w1n6o8q50k91'
down_revision: str | Sequence[str] | None = 'y5q0s2t94o35'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'mitra_feed_formulas',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('owner_user_id', sa.Uuid(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('unit_id', sa.Uuid(), sa.ForeignKey('mitra_farm_units.id', ondelete='CASCADE'), nullable=False),
        sa.Column('effective_from', sa.Date(), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=True),
        sa.Column('raw_materials', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('medicines', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('raw_kg', sa.Numeric(14, 3), nullable=False),
        sa.Column('medicine_kg', sa.Numeric(14, 3), nullable=False),
        sa.Column('raw_value_inr', sa.Numeric(14, 2), nullable=False),
        sa.Column('medicine_value_inr', sa.Numeric(14, 2), nullable=False),
        sa.Column('total_kg', sa.Numeric(14, 3), nullable=False),
        sa.Column('total_value_inr', sa.Numeric(14, 2), nullable=False),
        sa.Column('rate_per_kg_inr', sa.Numeric(12, 4), nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_mitra_feed_formulas')),
        sa.UniqueConstraint('unit_id', 'effective_from', name='uq_mitra_feed_formula_unit_date'),
        sa.CheckConstraint('total_kg > 0', name=op.f('ck_mitra_feed_formula_total_kg_pos')),
        sa.CheckConstraint('total_value_inr >= 0', name=op.f('ck_mitra_feed_formula_value_nonneg')),
        sa.CheckConstraint('rate_per_kg_inr >= 0', name=op.f('ck_mitra_feed_formula_rate_nonneg')),
    )
    op.create_index('ix_mitra_feed_formulas_owner_user_id', 'mitra_feed_formulas', ['owner_user_id'])
    op.create_index('ix_mitra_feed_formulas_unit_id', 'mitra_feed_formulas', ['unit_id'])


def downgrade() -> None:
    op.drop_index('ix_mitra_feed_formulas_unit_id', table_name='mitra_feed_formulas')
    op.drop_index('ix_mitra_feed_formulas_owner_user_id', table_name='mitra_feed_formulas')
    op.drop_table('mitra_feed_formulas')
