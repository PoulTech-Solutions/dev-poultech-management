"""mitra flock chicks_received and transport_mortality

Revision ID: s7t8u3v05e26
Revises: r6n0o2p94d25
Create Date: 2026-12-03

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 's7t8u3v05e26'
down_revision: str | Sequence[str] | None = 'r6n0o2p94d25'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('mitra_farm_units', sa.Column('chicks_received', sa.Integer(), nullable=True))
    op.add_column(
        'mitra_farm_units',
        sa.Column('transport_mortality', sa.Integer(), nullable=False, server_default='0'),
    )
    op.create_check_constraint(
        'ck_mitra_farm_units_transport_mort',
        'mitra_farm_units',
        'transport_mortality >= 0',
    )


def downgrade() -> None:
    op.drop_constraint('ck_mitra_farm_units_transport_mort', 'mitra_farm_units', type_='check')
    op.drop_column('mitra_farm_units', 'transport_mortality')
    op.drop_column('mitra_farm_units', 'chicks_received')