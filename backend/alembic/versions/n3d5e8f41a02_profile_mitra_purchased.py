"""user_profiles: mitra_purchased gate (default true until billing)

Revision ID: n3d5e8f41a02
Revises: n2c8d9e41f02
Create Date: 2026-11-25

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'n3d5e8f41a02'
down_revision: str | Sequence[str] | None = 'n2c8d9e41f02'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'user_profiles',
        sa.Column(
            'mitra_purchased',
            sa.Boolean(),
            nullable=False,
            server_default=sa.text('true'),
        ),
    )


def downgrade() -> None:
    op.drop_column('user_profiles', 'mitra_purchased')