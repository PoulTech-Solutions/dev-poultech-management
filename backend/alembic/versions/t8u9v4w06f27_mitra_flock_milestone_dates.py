"""mitra flock milestone dates and entry anchor

Revision ID: t8u9v4w06f27
Revises: s7t8u3v05e26
Create Date: 2026-12-04

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 't8u9v4w06f27'
down_revision: str | Sequence[str] | None = 's7t8u3v05e26'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('mitra_farm_units', sa.Column('grower_purchase_date', sa.Date(), nullable=True))
    op.add_column('mitra_farm_units', sa.Column('pullet_purchase_date', sa.Date(), nullable=True))
    op.add_column('mitra_farm_units', sa.Column('hen_housed_date', sa.Date(), nullable=True))
    op.add_column('mitra_farm_units', sa.Column('flock_entry_anchor', sa.String(length=8), nullable=True))
    op.create_check_constraint(
        'ck_mitra_farm_units_flock_anchor',
        'mitra_farm_units',
        "flock_entry_anchor IS NULL OR flock_entry_anchor IN ('hatch','gpd','ppd','hhd')",
    )


def downgrade() -> None:
    op.drop_constraint('ck_mitra_farm_units_flock_anchor', 'mitra_farm_units', type_='check')
    op.drop_column('mitra_farm_units', 'flock_entry_anchor')
    op.drop_column('mitra_farm_units', 'hen_housed_date')
    op.drop_column('mitra_farm_units', 'pullet_purchase_date')
    op.drop_column('mitra_farm_units', 'grower_purchase_date')