"""staff task tracker

Revision ID: t8q3r5s27g58
Revises: s7p2q4r16f47
Create Date: 2026-12-03

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 't8q3r5s27g58'
down_revision: str | Sequence[str] | None = 's7p2q4r16f47'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'staff_tasks',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('staff_user_id', sa.Uuid(), nullable=False),
        sa.Column('kind', sa.String(length=40), nullable=False),
        sa.Column('note', sa.String(length=500), nullable=False),
        sa.Column('subject', sa.String(length=160), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['staff_user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_staff_tasks_staff_user_id', 'staff_tasks', ['staff_user_id'])
    op.create_index('ix_staff_tasks_created_at', 'staff_tasks', ['created_at'])


def downgrade() -> None:
    op.drop_index('ix_staff_tasks_created_at', table_name='staff_tasks')
    op.drop_index('ix_staff_tasks_staff_user_id', table_name='staff_tasks')
    op.drop_table('staff_tasks')
