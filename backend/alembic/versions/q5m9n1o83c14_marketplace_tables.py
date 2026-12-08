"""marketplace products cart orders

Revision ID: q5m9n1o83c14
Revises: p4l8t0f72b03
Create Date: 2026-12-01

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'q5m9n1o83c14'
down_revision: str | Sequence[str] | None = 'p4l8t0f72b03'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'marketplace_products',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('seller_user_id', sa.Uuid(), nullable=True),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('category', sa.String(length=64), nullable=False),
        sa.Column('description', sa.Text(), server_default='', nullable=False),
        sa.Column('price_paise', sa.Integer(), nullable=False),
        sa.Column('unit', sa.String(length=64), nullable=False),
        sa.Column('picture_key', sa.String(length=64), server_default='sack', nullable=False),
        sa.Column('image_url', sa.String(length=500), nullable=True),
        sa.Column('stock_qty', sa.Integer(), server_default='0', nullable=False),
        sa.Column('stock_status', sa.String(length=32), server_default='in_stock', nullable=False),
        sa.Column('rating', sa.String(length=8), server_default='4.5', nullable=False),
        sa.Column('dealer_name', sa.String(length=200), nullable=False),
        sa.Column('dealer_phone', sa.String(length=16), nullable=False),
        sa.Column('status', sa.String(length=32), server_default='active', nullable=False),
        sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint('price_paise >= 0', name='ck_marketplace_products_price'),
        sa.CheckConstraint('stock_qty >= 0', name='ck_marketplace_products_stock_qty'),
        sa.CheckConstraint(
            "category IN ('Chicks','Feed','Equipment')",
            name='ck_marketplace_products_category',
        ),
        sa.CheckConstraint(
            "stock_status IN ('in_stock','out_of_stock','limited')",
            name='ck_marketplace_products_stock_status',
        ),
        sa.CheckConstraint(
            "status IN ('draft','active','paused','rejected')",
            name='ck_marketplace_products_status',
        ),
        sa.ForeignKeyConstraint(['seller_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_marketplace_products_seller_user_id', 'marketplace_products', ['seller_user_id'])
    op.create_index('ix_marketplace_products_status', 'marketplace_products', ['status'])
    op.create_index('ix_marketplace_products_deleted_at', 'marketplace_products', ['deleted_at'])
    op.create_index(
        'ix_marketplace_products_active_cat',
        'marketplace_products',
        ['category'],
        postgresql_where=sa.text("deleted_at IS NULL AND status = 'active'"),
    )

    op.create_table(
        'marketplace_carts',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id'),
    )

    op.create_table(
        'marketplace_cart_items',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('cart_id', sa.Uuid(), nullable=False),
        sa.Column('product_id', sa.Uuid(), nullable=False),
        sa.Column('quantity', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint('quantity > 0', name='ck_marketplace_cart_qty'),
        sa.ForeignKeyConstraint(['cart_id'], ['marketplace_carts.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['product_id'], ['marketplace_products.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('cart_id', 'product_id', name='uq_marketplace_cart_product'),
    )
    op.create_index('ix_marketplace_cart_items_cart_id', 'marketplace_cart_items', ['cart_id'])

    op.create_table(
        'marketplace_orders',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('buyer_user_id', sa.Uuid(), nullable=False),
        sa.Column('status', sa.String(length=32), nullable=False),
        sa.Column('delivery_phone', sa.String(length=16), nullable=False),
        sa.Column('delivery_note', sa.Text(), server_default='', nullable=False),
        sa.Column('subtotal_paise', sa.Integer(), nullable=False),
        sa.Column('tax_paise', sa.Integer(), server_default='0', nullable=False),
        sa.Column('total_paise', sa.Integer(), nullable=False),
        sa.Column('currency', sa.String(length=3), server_default='INR', nullable=False),
        sa.Column('idempotency_key', sa.String(length=64), nullable=False),
        sa.Column('gateway_order_id', sa.String(length=120), nullable=True),
        sa.Column('gateway_payment_id', sa.String(length=120), nullable=True),
        sa.Column('payment_method', sa.String(length=32), nullable=True),
        sa.Column('paid_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending_payment','paid','confirmed','delivered','cancelled')",
            name='ck_marketplace_orders_status',
        ),
        sa.CheckConstraint('subtotal_paise >= 0', name='ck_marketplace_orders_subtotal'),
        sa.CheckConstraint('tax_paise >= 0', name='ck_marketplace_orders_tax'),
        sa.CheckConstraint('total_paise >= 0', name='ck_marketplace_orders_total'),
        sa.ForeignKeyConstraint(['buyer_user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('idempotency_key', name='uq_marketplace_orders_idempotency'),
    )
    op.create_index('ix_marketplace_orders_buyer_user_id', 'marketplace_orders', ['buyer_user_id'])
    op.create_index('ix_marketplace_orders_status', 'marketplace_orders', ['status'])
    op.create_index('ix_marketplace_orders_buyer_status', 'marketplace_orders', ['buyer_user_id', 'status'])

    op.create_table(
        'marketplace_order_items',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('order_id', sa.Uuid(), nullable=False),
        sa.Column('product_id', sa.Uuid(), nullable=True),
        sa.Column('seller_user_id', sa.Uuid(), nullable=True),
        sa.Column('product_name', sa.String(length=200), nullable=False),
        sa.Column('category', sa.String(length=64), nullable=False),
        sa.Column('unit', sa.String(length=64), nullable=False),
        sa.Column('picture_key', sa.String(length=64), server_default='sack', nullable=False),
        sa.Column('dealer_name', sa.String(length=200), nullable=False),
        sa.Column('unit_price_paise', sa.Integer(), nullable=False),
        sa.Column('quantity', sa.Integer(), nullable=False),
        sa.Column('line_total_paise', sa.Integer(), nullable=False),
        sa.Column('seller_status', sa.String(length=32), server_default='paid', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint('quantity > 0', name='ck_marketplace_order_items_qty'),
        sa.CheckConstraint('unit_price_paise >= 0', name='ck_marketplace_order_items_price'),
        sa.CheckConstraint('line_total_paise >= 0', name='ck_marketplace_order_items_total'),
        sa.CheckConstraint(
            "seller_status IN ('paid','confirmed','delivered')",
            name='ck_marketplace_order_items_seller_status',
        ),
        sa.ForeignKeyConstraint(['order_id'], ['marketplace_orders.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['product_id'], ['marketplace_products.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['seller_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_marketplace_order_items_order_id', 'marketplace_order_items', ['order_id'])
    op.create_index('ix_marketplace_order_items_seller_user_id', 'marketplace_order_items', ['seller_user_id'])


def downgrade() -> None:
    op.drop_table('marketplace_order_items')
    op.drop_table('marketplace_orders')
    op.drop_table('marketplace_cart_items')
    op.drop_table('marketplace_carts')
    op.drop_index('ix_marketplace_products_active_cat', table_name='marketplace_products')
    op.drop_table('marketplace_products')
