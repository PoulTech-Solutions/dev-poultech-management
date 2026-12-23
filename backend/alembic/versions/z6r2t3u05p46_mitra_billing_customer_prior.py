"""mitra billing customer code, customer_id on sales, prior rollups

Revision ID: z6r2t3u05p46
Revises: w1n6o8q50k91
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'z6r2t3u05p46'
down_revision: str | Sequence[str] | None = 'w1n6o8q50k91'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'mitra_billing_customers',
        sa.Column('customer_code', sa.String(length=32), nullable=True),
    )
    op.create_index(
        'ix_mitra_billing_customers_owner_code',
        'mitra_billing_customers',
        ['owner_user_id', 'customer_code'],
        unique=True,
    )

    op.add_column(
        'mitra_billing_sales',
        sa.Column('billing_customer_id', postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        'mitra_billing_sales',
        sa.Column('included_prior_inr', sa.Numeric(12, 2), nullable=False, server_default='0'),
    )
    op.create_foreign_key(
        'fk_mitra_billing_sales_customer',
        'mitra_billing_sales',
        'mitra_billing_customers',
        ['billing_customer_id'],
        ['id'],
        ondelete='SET NULL',
    )
    op.create_index(
        'ix_mitra_billing_sales_billing_customer',
        'mitra_billing_sales',
        ['billing_customer_id'],
    )

    op.create_table(
        'mitra_billing_prior_rollups',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('owner_user_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('farm_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('source_unit_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('source_invoice_no', sa.String(length=64), nullable=False),
        sa.Column('target_unit_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('target_invoice_no', sa.String(length=64), nullable=False),
        sa.Column('amount_inr', sa.Numeric(12, 2), nullable=False),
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
        sa.ForeignKeyConstraint(['farm_id'], ['mitra_farms.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['owner_user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['source_unit_id'], ['mitra_farm_units.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['target_unit_id'], ['mitra_farm_units.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint(
            'source_unit_id',
            'source_invoice_no',
            name='uq_mitra_billing_prior_rollup_source',
        ),
    )
    op.create_index(
        'ix_mitra_billing_prior_rollups_target',
        'mitra_billing_prior_rollups',
        ['target_unit_id', 'target_invoice_no'],
    )

    conn = op.get_bind()
    conn.execute(
        sa.text(
            """
            WITH numbered AS (
                SELECT id, owner_user_id,
                       ROW_NUMBER() OVER (PARTITION BY owner_user_id ORDER BY created_at, id) AS rn
                FROM mitra_billing_customers
            )
            UPDATE mitra_billing_customers c
            SET customer_code = 'CUST-' || LPAD(numbered.rn::text, 5, '0')
            FROM numbered
            WHERE c.id = numbered.id
            """
        )
    )
    op.alter_column('mitra_billing_customers', 'customer_code', nullable=False)


def downgrade() -> None:
    op.drop_table('mitra_billing_prior_rollups')
    op.drop_constraint('fk_mitra_billing_sales_customer', 'mitra_billing_sales', type_='foreignkey')
    op.drop_index('ix_mitra_billing_sales_billing_customer', 'mitra_billing_sales')
    op.drop_column('mitra_billing_sales', 'included_prior_inr')
    op.drop_column('mitra_billing_sales', 'billing_customer_id')
    op.drop_index('ix_mitra_billing_customers_owner_code', 'mitra_billing_customers')
    op.drop_column('mitra_billing_customers', 'customer_code')