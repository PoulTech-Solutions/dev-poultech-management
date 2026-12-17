"""mitra unit sellable inventory, billing bill_kind, billing customers

Revision ID: x4p9r1s83n24
Revises: w2n7p9q61l02
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'x4p9r1s83n24'
down_revision: str | Sequence[str] | None = 'w2n7p9q61l02'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'mitra_billing_sales',
        sa.Column('bill_kind', sa.String(length=16), nullable=True),
    )
    op.add_column(
        'mitra_billing_sales',
        sa.Column('hamali_inr', sa.Numeric(12, 2), server_default='0', nullable=False),
    )
    op.add_column(
        'mitra_billing_sales',
        sa.Column('transport_inr', sa.Numeric(12, 2), server_default='0', nullable=False),
    )
    op.create_check_constraint(
        'ck_mitra_billing_bill_kind',
        'mitra_billing_sales',
        "bill_kind IS NULL OR bill_kind IN ('eggs','litter','culls','gunny')",
    )

    op.create_table(
        'mitra_unit_inventory',
        sa.Column('unit_id', sa.Uuid(), nullable=False),
        sa.Column('culls_stock', sa.Integer(), server_default='0', nullable=False),
        sa.Column('eggs_available', sa.Integer(), server_default='0', nullable=False),
        sa.Column('eggs_lifetime', sa.Integer(), server_default='0', nullable=False),
        sa.Column('breakage_cumulative', sa.Integer(), server_default='0', nullable=False),
        sa.Column(
            'updated_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(['unit_id'], ['mitra_farm_units.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('unit_id'),
        sa.CheckConstraint('culls_stock >= 0', name='ck_mitra_unit_inventory_culls_nonneg'),
        sa.CheckConstraint('eggs_available >= 0', name='ck_mitra_unit_inventory_eggs_avail_nonneg'),
        sa.CheckConstraint('eggs_lifetime >= 0', name='ck_mitra_unit_inventory_eggs_life_nonneg'),
        sa.CheckConstraint(
            'breakage_cumulative >= 0', name='ck_mitra_unit_inventory_breakage_nonneg'
        ),
    )

    op.create_table(
        'mitra_billing_customers',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('owner_user_id', sa.Uuid(), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('contact_phone', sa.String(length=20), nullable=True),
        sa.Column('address', sa.String(length=500), nullable=True),
        sa.Column('email', sa.String(length=254), nullable=True),
        sa.Column(
            'created_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.Column(
            'updated_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(['owner_user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        'ix_mitra_billing_customers_owner_name',
        'mitra_billing_customers',
        ['owner_user_id', 'name'],
    )


def downgrade() -> None:
    op.drop_index('ix_mitra_billing_customers_owner_name', table_name='mitra_billing_customers')
    op.drop_table('mitra_billing_customers')
    op.drop_table('mitra_unit_inventory')
    op.drop_constraint('ck_mitra_billing_bill_kind', 'mitra_billing_sales', type_='check')
    op.drop_column('mitra_billing_sales', 'transport_inr')
    op.drop_column('mitra_billing_sales', 'hamali_inr')
    op.drop_column('mitra_billing_sales', 'bill_kind')