"""owner payment details on user_profiles

Revision ID: w2n7p9q61l02
Revises: v0m5n7p49j80
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'w2n7p9q61l02'
down_revision: str | Sequence[str] | None = 'v0m5n7p49j80'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('user_profiles', sa.Column('payment_account_holder', sa.String(length=120), nullable=True))
    op.add_column('user_profiles', sa.Column('payment_bank_name', sa.String(length=120), nullable=True))
    op.add_column('user_profiles', sa.Column('payment_account_number', sa.String(length=34), nullable=True))
    op.add_column('user_profiles', sa.Column('payment_ifsc', sa.String(length=11), nullable=True))
    op.add_column('user_profiles', sa.Column('payment_upi_id', sa.String(length=100), nullable=True))


def downgrade() -> None:
    op.drop_column('user_profiles', 'payment_upi_id')
    op.drop_column('user_profiles', 'payment_ifsc')
    op.drop_column('user_profiles', 'payment_account_number')
    op.drop_column('user_profiles', 'payment_bank_name')
    op.drop_column('user_profiles', 'payment_account_holder')