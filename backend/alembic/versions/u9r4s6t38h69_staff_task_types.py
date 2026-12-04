"""staff task types

Revision ID: u9r4s6t38h69
Revises: t8q3r5s27g58
Create Date: 2026-12-04

"""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = 'u9r4s6t38h69'
down_revision: str | Sequence[str] | None = 't8q3r5s27g58'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BUILTINS = (
    ('call_user', 'Called a user', 1),
    ('raw_material_rate', 'Raw material rate', 2),
    ('egg_rate', 'Egg rate', 3),
    ('broiler_rate', 'Broiler rate', 4),
    ('cull_rate', 'Cull rate', 5),
    ('other', 'Other', 6),
)


def upgrade() -> None:
    op.create_table(
        'staff_task_types',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('slug', sa.String(length=40), nullable=False),
        sa.Column('label', sa.String(length=80), nullable=False),
        sa.Column('sort_order', sa.Integer(), server_default=sa.text('100'), nullable=False),
        sa.Column('is_builtin', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('slug'),
    )
    now = datetime.now(UTC)
    table = sa.table(
        'staff_task_types',
        sa.column('id', sa.Uuid()),
        sa.column('slug', sa.String()),
        sa.column('label', sa.String()),
        sa.column('sort_order', sa.Integer()),
        sa.column('is_builtin', sa.Boolean()),
        sa.column('created_at', sa.DateTime(timezone=True)),
        sa.column('updated_at', sa.DateTime(timezone=True)),
    )
    op.bulk_insert(
        table,
        [
            {
                'id': uuid.uuid4(),
                'slug': slug,
                'label': label,
                'sort_order': order,
                'is_builtin': True,
                'created_at': now,
                'updated_at': now,
            }
            for slug, label, order in _BUILTINS
        ],
    )


def downgrade() -> None:
    op.drop_table('staff_task_types')
