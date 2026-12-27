"""mitra billing sales unit FK restrict — keep invoice history when unit archived

Revision ID: a8t4u5v16q47
Revises: z6r2t3u05p46
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.sql.elements import conv

revision: str = 'a8t4u5v16q47'
down_revision: str | Sequence[str] | None = 'z6r2t3u05p46'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# conv(), not op.f(): op is only usable inside upgrade()/downgrade(), and a module-level
# op.f() broke 'alembic heads/history' for the whole project.
_SALES_UNIT_FK = conv('fk_mitra_billing_sales_unit_id_mitra_farm_units')
_ROLLUP_TABLE = 'mitra_billing_prior_rollups'
_ROLLUP_COLS = ('farm_id', 'source_unit_id', 'target_unit_id')


def _rollup_fk_by_column(conn: sa.Connection) -> dict[str, str]:
    rows = conn.execute(
        sa.text(
            """
            SELECT a.attname AS column_name, c.conname AS constraint_name
            FROM pg_constraint c
            JOIN pg_class t ON c.conrelid = t.oid
            JOIN LATERAL unnest(c.conkey) AS k(attnum) ON true
            JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = k.attnum
            WHERE t.relname = :table
              AND c.contype = 'f'
              AND array_length(c.conkey, 1) = 1
            """
        ),
        {'table': _ROLLUP_TABLE},
    ).mappings()
    return {str(row['column_name']): str(row['constraint_name']) for row in rows}


def _replace_rollup_fks(*, ondelete: str, name_suffix: str) -> None:
    conn = op.get_bind()
    if _ROLLUP_TABLE not in sa.inspect(conn).get_table_names():
        return
    by_col = _rollup_fk_by_column(conn)
    ref = {
        'farm_id': 'mitra_farms',
        'source_unit_id': 'mitra_farm_units',
        'target_unit_id': 'mitra_farm_units',
    }
    for col in _ROLLUP_COLS:
        cname = by_col.get(col)
        if cname:
            op.drop_constraint(cname, _ROLLUP_TABLE, type_='foreignkey')
        op.create_foreign_key(
            f'fk_mitra_billing_prior_rollups_{col}_{name_suffix}',
            _ROLLUP_TABLE,
            ref[col],
            [col],
            ['id'],
            ondelete=ondelete,
        )


def upgrade() -> None:
    op.drop_constraint(_SALES_UNIT_FK, 'mitra_billing_sales', type_='foreignkey')
    op.create_foreign_key(
        _SALES_UNIT_FK,
        'mitra_billing_sales',
        'mitra_farm_units',
        ['unit_id'],
        ['id'],
        ondelete='RESTRICT',
    )
    _replace_rollup_fks(ondelete='RESTRICT', name_suffix='restrict')


def downgrade() -> None:
    _replace_rollup_fks(ondelete='CASCADE', name_suffix='cascade')
    op.drop_constraint(_SALES_UNIT_FK, 'mitra_billing_sales', type_='foreignkey')
    op.create_foreign_key(
        _SALES_UNIT_FK,
        'mitra_billing_sales',
        'mitra_farm_units',
        ['unit_id'],
        ['id'],
        ondelete='CASCADE',
    )
