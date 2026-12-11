"""marketplace commerce v2: checkout, payments, settlements, notifications

Revision ID: v0m5n7p49j80
Revises: u9r4s6t38h69
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'v0m5n7p49j80'
down_revision: str | Sequence[str] | None = 'u9r4s6t38h69'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'marketplace_checkouts',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('buyer_user_id', sa.Uuid(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('status', sa.String(length=32), nullable=False),
        sa.Column('delivery_phone', sa.String(length=16), nullable=False),
        sa.Column('delivery_note', sa.Text(), server_default='', nullable=False),
        sa.Column('subtotal_paise', sa.Integer(), nullable=False),
        sa.Column('tax_paise', sa.Integer(), server_default='0', nullable=False),
        sa.Column('total_paise', sa.Integer(), nullable=False),
        sa.Column('currency', sa.String(length=3), server_default='INR', nullable=False),
        sa.Column('idempotency_key', sa.String(length=64), nullable=False),
        sa.Column('gateway_order_id', sa.String(length=120), nullable=True),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_marketplace_checkouts')),
        sa.UniqueConstraint('idempotency_key', name='uq_marketplace_checkouts_idempotency'),
        sa.CheckConstraint(
            "status IN ('pending_payment','paid','cancelled','refunded')",
            name='ck_marketplace_checkouts_status',
        ),
    )
    op.create_index('ix_marketplace_checkouts_buyer', 'marketplace_checkouts', ['buyer_user_id'])

    op.create_table(
        'marketplace_payments',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column(
            'checkout_id',
            sa.Uuid(),
            sa.ForeignKey('marketplace_checkouts.id', ondelete='CASCADE'),
            nullable=False,
        ),
        sa.Column('status', sa.String(length=32), nullable=False),
        sa.Column('amount_paise', sa.Integer(), nullable=False),
        sa.Column('currency', sa.String(length=3), server_default='INR', nullable=False),
        sa.Column('gateway_order_id', sa.String(length=120), nullable=True),
        sa.Column('gateway_payment_id', sa.String(length=120), nullable=True),
        sa.Column('payment_method', sa.String(length=32), nullable=True),
        sa.Column('paid_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('failure_reason', sa.String(length=240), nullable=True),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_marketplace_payments')),
        sa.UniqueConstraint('checkout_id', name='uq_marketplace_payments_checkout'),
        sa.CheckConstraint(
            "status IN ('created','pending','captured','failed','refunded')",
            name='ck_marketplace_payments_status',
        ),
    )
    op.create_index('ix_marketplace_payments_gateway_order', 'marketplace_payments', ['gateway_order_id'])

    op.create_table(
        'marketplace_settlements',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column(
            'order_id',
            sa.Uuid(),
            sa.ForeignKey('marketplace_orders.id', ondelete='CASCADE'),
            nullable=False,
        ),
        sa.Column('seller_user_id', sa.Uuid(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('gross_paise', sa.Integer(), nullable=False),
        sa.Column('fee_paise', sa.Integer(), server_default='0', nullable=False),
        sa.Column('net_paise', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=32), nullable=False),
        sa.Column('hold_until', sa.DateTime(timezone=True), nullable=True),
        sa.Column('paid_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('notes', sa.String(length=500), nullable=True),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_marketplace_settlements')),
        sa.UniqueConstraint('order_id', 'seller_user_id', name='uq_marketplace_settlements_order_seller'),
        sa.CheckConstraint(
            "status IN ('held','payable','paid','failed','reversed')",
            name='ck_marketplace_settlements_status',
        ),
    )
    op.create_index('ix_marketplace_settlements_seller_status', 'marketplace_settlements', ['seller_user_id', 'status'])

    op.create_table(
        'marketplace_notifications',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('user_id', sa.Uuid(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('type', sa.String(length=64), nullable=False),
        sa.Column('title', sa.String(length=200), nullable=False),
        sa.Column('body', sa.String(length=1000), nullable=False),
        sa.Column('order_id', sa.Uuid(), sa.ForeignKey('marketplace_orders.id', ondelete='SET NULL'), nullable=True),
        sa.Column('read_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_marketplace_notifications')),
    )
    op.create_index('ix_marketplace_notifications_user', 'marketplace_notifications', ['user_id', 'read_at'])

    op.add_column('marketplace_orders', sa.Column('checkout_id', sa.Uuid(), nullable=True))
    op.add_column('marketplace_orders', sa.Column('seller_user_id', sa.Uuid(), nullable=True))
    op.create_foreign_key(
        'fk_marketplace_orders_checkout_id_marketplace_checkouts',
        'marketplace_orders',
        'marketplace_checkouts',
        ['checkout_id'],
        ['id'],
        ondelete='SET NULL',
    )
    op.create_foreign_key(
        'fk_marketplace_orders_seller_user_id_users',
        'marketplace_orders',
        'users',
        ['seller_user_id'],
        ['id'],
        ondelete='SET NULL',
    )
    op.create_index('ix_marketplace_orders_checkout', 'marketplace_orders', ['checkout_id'])

    op.drop_constraint('ck_marketplace_orders_status', 'marketplace_orders', type_='check')
    op.create_check_constraint(
        'ck_marketplace_orders_status',
        'marketplace_orders',
        "status IN ('pending_payment','paid','accepted','shipped','delivered','completed','cancelled','refunded')",
    )

    op.drop_constraint('ck_marketplace_order_items_seller_status', 'marketplace_order_items', type_='check')
    op.create_check_constraint(
        'ck_marketplace_order_items_seller_status',
        'marketplace_order_items',
        "seller_status IN ('paid','accepted','confirmed','shipped','delivered','cancelled','refunded')",
    )


def downgrade() -> None:
    op.drop_constraint('ck_marketplace_order_items_seller_status', 'marketplace_order_items', type_='check')
    op.create_check_constraint(
        'ck_marketplace_order_items_seller_status',
        'marketplace_order_items',
        "seller_status IN ('paid','confirmed','delivered')",
    )
    op.drop_constraint('ck_marketplace_orders_status', 'marketplace_orders', type_='check')
    op.create_check_constraint(
        'ck_marketplace_orders_status',
        'marketplace_orders',
        "status IN ('pending_payment','paid','confirmed','delivered','cancelled')",
    )
    op.drop_constraint('fk_marketplace_orders_seller_user_id_users', 'marketplace_orders', type_='foreignkey')
    op.drop_constraint(
        'fk_marketplace_orders_checkout_id_marketplace_checkouts', 'marketplace_orders', type_='foreignkey'
    )
    op.drop_index('ix_marketplace_orders_checkout', table_name='marketplace_orders')
    op.drop_column('marketplace_orders', 'seller_user_id')
    op.drop_column('marketplace_orders', 'checkout_id')
    op.drop_table('marketplace_notifications')
    op.drop_table('marketplace_settlements')
    op.drop_table('marketplace_payments')
    op.drop_table('marketplace_checkouts')
