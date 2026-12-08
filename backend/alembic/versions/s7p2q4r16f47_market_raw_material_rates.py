"""market raw material ₹/kg rates

Revision ID: s7p2q4r16f47
Revises: r6n0o2p94d25
Create Date: 2026-12-03

"""

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 's7p2q4r16f47'
down_revision: str | Sequence[str] | None = 't8u9v4w06f27'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Same sample ₹/kg as the Expo catalog, so every farmer starts from one list.
_SEED: tuple[tuple[str, str], ...] = (
    ('maize', '24.00'),
    ('bajara', '22.00'),
    ('jowari', '23.00'),
    ('wheat', '26.00'),
    ('broken-rice', '28.00'),
    ('rice-polish', '16.00'),
    ('dorb', '18.00'),
    ('soya-doc', '48.00'),
    ('full-fat-soya', '55.00'),
    ('rapeseed-doc', '42.00'),
    ('mustard-doc', '40.00'),
    ('gne', '36.00'),
    ('ddgs', '22.00'),
    ('sunflower-doc', '30.00'),
    ('gnc', '34.00'),
    ('cotton-seed-meal', '32.00'),
    ('fish-meal', '85.00'),
    ('mgm', '38.00'),
    ('rgm', '28.00'),
    ('guar-korma', '33.00'),
    ('soya-hi-pro', '52.00'),
    ('mbm', '45.00'),
)


def upgrade() -> None:
    op.create_table(
        'market_raw_material_rates',
        sa.Column('code', sa.String(length=40), nullable=False),
        sa.Column('price', sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column('updated_by', sa.Uuid(), nullable=True),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint('price >= 0 AND price <= 999999.99', name=op.f('ck_market_raw_material_price')),
        sa.ForeignKeyConstraint(
            ['updated_by'],
            ['users.id'],
            name=op.f('fk_market_raw_material_rates_updated_by_users'),
            ondelete='SET NULL',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_market_raw_material_rates')),
        sa.UniqueConstraint('code', name=op.f('uq_market_raw_material_rates_code')),
    )
    rates = sa.table(
        'market_raw_material_rates',
        sa.column('id', sa.Uuid()),
        sa.column('code', sa.String()),
        sa.column('price', sa.Numeric()),
    )
    op.bulk_insert(
        rates,
        [{'id': uuid.uuid4(), 'code': code, 'price': price} for code, price in _SEED],
    )
    op.execute(
        sa.text(
            """
            UPDATE permissions
            SET description = 'Update culls, broiler, and feed raw-material ₹/kg rates'
            WHERE code = 'market:rates:manage'
            """
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            """
            UPDATE permissions
            SET description = 'Update culls and broiler market rates (manual; API sync later)'
            WHERE code = 'market:rates:manage'
            """
        )
    )
    op.drop_table('market_raw_material_rates')
