"""geo: index state+district for admin district catalog

Revision ID: n2c8d9e41f02
Revises: n1b4c7d28e30
Create Date: 2026-11-25

"""

from collections.abc import Sequence

from alembic import op

revision: str = 'n2c8d9e41f02'
down_revision: str | Sequence[str] | None = 'n1b4c7d28e30'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # d1e4c7a92b51 on the other branch creates the same index; a fresh database runs
    # both, so this one must not fail when the index is already there.
    op.create_index(
        'ix_geo_pincodes_state_district',
        'geo_pincodes',
        ['state', 'district'],
        unique=False,
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_index('ix_geo_pincodes_state_district', table_name='geo_pincodes', if_exists=True)