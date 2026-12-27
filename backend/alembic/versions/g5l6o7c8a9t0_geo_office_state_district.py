"""geo_offices: state + district per office, so a pincode can span districts

Revision ID: g5l6o7c8a9t0
Revises: c1w2l3t4r5f6
Create Date: 2026-12-27

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'g5l6o7c8a9t0'
down_revision: str | Sequence[str] | None = 'c1w2l3t4r5f6'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Left empty here; scripts.seed_locations fills them. Queries fall back to the
    # pincode's own state/district while they are NULL.
    op.add_column('geo_offices', sa.Column('state', sa.String(length=100), nullable=True))
    op.add_column('geo_offices', sa.Column('district', sa.String(length=100), nullable=True))
    op.create_index('ix_geo_offices_state_district', 'geo_offices', ['state', 'district'])


def downgrade() -> None:
    op.drop_index('ix_geo_offices_state_district', table_name='geo_offices')
    op.drop_column('geo_offices', 'district')
    op.drop_column('geo_offices', 'state')
