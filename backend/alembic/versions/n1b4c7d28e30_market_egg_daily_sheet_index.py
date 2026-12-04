"""market: index egg daily by zone + NECC sheet period

Revision ID: n1b4c7d28e30
Revises: m9a1b2c34d56
Create Date: 2026-11-25

"""

from collections.abc import Sequence

from alembic import op

revision: str = 'n1b4c7d28e30'
down_revision: str | Sequence[str] | None = 'm9a1b2c34d56'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        'ix_market_egg_daily_zone_sheet_period',
        'market_egg_daily',
        ['zone_id', 'sheet_year', 'sheet_month'],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index('ix_market_egg_daily_zone_sheet_period', table_name='market_egg_daily')