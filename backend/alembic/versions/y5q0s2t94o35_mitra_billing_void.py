"""mitra billing voided_at for cancel / stock restore

Revision ID: y5q0s2t94o35
Revises: x4p9r1s83n24
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'y5q0s2t94o35'
down_revision: str | Sequence[str] | None = 'x4p9r1s83n24'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'mitra_billing_sales',
        sa.Column('voided_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index('ix_mitra_billing_sales_unit_voided', 'mitra_billing_sales', ['unit_id', 'voided_at'])


def downgrade() -> None:
    op.drop_index('ix_mitra_billing_sales_unit_voided', table_name='mitra_billing_sales')
    op.drop_column('mitra_billing_sales', 'voided_at')