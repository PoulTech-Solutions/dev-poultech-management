"""geo: index state+district for admin district catalog

Revision ID: n2c8d9e41f02
Revises: n1b4c7d28e30
Create Date: 2026-11-25

Index may already exist from d1e4c7a92b51 — create is idempotent.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'n2c8d9e41f02'
down_revision: str | Sequence[str] | None = 'n1b4c7d28e30'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        sa.text(
            'CREATE INDEX IF NOT EXISTS ix_geo_pincodes_state_district '
            'ON geo_pincodes (state, district)'
        )
    )


def downgrade() -> None:
    op.execute(sa.text('DROP INDEX IF EXISTS ix_geo_pincodes_state_district'))
