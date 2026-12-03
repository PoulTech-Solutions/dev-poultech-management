"""mitra farms parent + unit farm_id

Revision ID: r6n0o2p94d25
Revises: q5m9n1o83c14
Create Date: 2026-12-02

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'r6n0o2p94d25'
down_revision: str | Sequence[str] | None = 'q5m9n1o83c14'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'mitra_farms',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('owner_user_id', sa.Uuid(), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('contact_phone', sa.String(length=16), nullable=False),
        sa.Column('state', sa.String(length=100), nullable=False),
        sa.Column('district', sa.String(length=100), nullable=False),
        sa.Column('tehsil', sa.String(length=100), nullable=True),
        sa.Column('village_city', sa.String(length=100), nullable=True),
        sa.Column('pincode', sa.String(length=6), nullable=True),
        sa.Column('address_line1', sa.String(length=255), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("contact_phone ~ '^[+]91[6-9][0-9]{9}$'", name=op.f('ck_mitra_farms_phone')),
        sa.CheckConstraint(
            "pincode IS NULL OR pincode ~ '^[1-9][0-9]{5}$'", name=op.f('ck_mitra_farms_pincode')
        ),
        sa.ForeignKeyConstraint(
            ['owner_user_id'],
            ['users.id'],
            name=op.f('fk_mitra_farms_owner_user_id_users'),
            ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_mitra_farms')),
    )
    op.create_index(op.f('ix_mitra_farms_owner_user_id'), 'mitra_farms', ['owner_user_id'], unique=False)
    op.create_index(op.f('ix_mitra_farms_deleted_at'), 'mitra_farms', ['deleted_at'], unique=False)
    op.create_index(
        'ix_mitra_farms_owner_active',
        'mitra_farms',
        ['owner_user_id'],
        unique=False,
        postgresql_where=sa.text('deleted_at IS NULL'),
    )

    op.add_column('mitra_farm_units', sa.Column('farm_id', sa.Uuid(), nullable=True))

    # Backfill: one farm per existing unit; rename unit to Shed 1.
    op.execute(
        sa.text(
            """
            CREATE TEMP TABLE _mitra_unit_farm_map AS
            SELECT id AS unit_id, gen_random_uuid() AS farm_id
            FROM mitra_farm_units
            """
        )
    )
    op.execute(
        sa.text(
            """
            INSERT INTO mitra_farms (
                id, owner_user_id, name, contact_phone, state, district,
                tehsil, village_city, pincode, address_line1, notes,
                created_at, updated_at, deleted_at
            )
            SELECT
                m.farm_id,
                u.owner_user_id,
                u.name,
                u.contact_phone,
                u.state,
                u.district,
                u.tehsil,
                u.village_city,
                u.pincode,
                u.address_line1,
                u.notes,
                u.created_at,
                u.updated_at,
                u.deleted_at
            FROM mitra_farm_units u
            JOIN _mitra_unit_farm_map m ON m.unit_id = u.id
            """
        )
    )
    op.execute(
        sa.text(
            """
            UPDATE mitra_farm_units AS u
            SET farm_id = m.farm_id,
                name = 'Shed 1'
            FROM _mitra_unit_farm_map AS m
            WHERE m.unit_id = u.id
            """
        )
    )
    op.execute(sa.text('DROP TABLE _mitra_unit_farm_map'))

    op.alter_column('mitra_farm_units', 'farm_id', nullable=False)
    op.create_foreign_key(
        op.f('fk_mitra_farm_units_farm_id_mitra_farms'),
        'mitra_farm_units',
        'mitra_farms',
        ['farm_id'],
        ['id'],
        ondelete='CASCADE',
    )
    op.create_index(op.f('ix_mitra_farm_units_farm_id'), 'mitra_farm_units', ['farm_id'], unique=False)
    op.create_index(
        'ix_mitra_farm_units_farm_active',
        'mitra_farm_units',
        ['farm_id'],
        unique=False,
        postgresql_where=sa.text('deleted_at IS NULL'),
    )


def downgrade() -> None:
    op.drop_index('ix_mitra_farm_units_farm_active', table_name='mitra_farm_units')
    op.drop_index(op.f('ix_mitra_farm_units_farm_id'), table_name='mitra_farm_units')
    op.drop_constraint(op.f('fk_mitra_farm_units_farm_id_mitra_farms'), 'mitra_farm_units', type_='foreignkey')
    op.drop_column('mitra_farm_units', 'farm_id')
    op.drop_index('ix_mitra_farms_owner_active', table_name='mitra_farms')
    op.drop_index(op.f('ix_mitra_farms_deleted_at'), table_name='mitra_farms')
    op.drop_index(op.f('ix_mitra_farms_owner_user_id'), table_name='mitra_farms')
    op.drop_table('mitra_farms')
