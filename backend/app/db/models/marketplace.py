from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import SoftDeleteMixin, TimestampMixin, UUIDPrimaryKeyMixin


class MarketplaceProduct(Base, UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin):
    __tablename__ = 'marketplace_products'

    seller_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='SET NULL'), index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default='')
    price_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    unit: Mapped[str] = mapped_column(String(64), nullable=False)
    picture_key: Mapped[str] = mapped_column(String(64), nullable=False, server_default='sack')
    image_url: Mapped[str | None] = mapped_column(String(500))
    stock_qty: Mapped[int] = mapped_column(Integer, nullable=False, server_default='0')
    stock_status: Mapped[str] = mapped_column(String(32), nullable=False, server_default='in_stock')
    rating: Mapped[str] = mapped_column(String(8), nullable=False, server_default='4.5')
    dealer_name: Mapped[str] = mapped_column(String(200), nullable=False)
    dealer_phone: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default='active', index=True)

    __table_args__ = (
        CheckConstraint('price_paise >= 0', name='ck_marketplace_products_price'),
        CheckConstraint('stock_qty >= 0', name='ck_marketplace_products_stock_qty'),
        CheckConstraint(
            "category IN ('Chicks','Feed','Equipment')",
            name='ck_marketplace_products_category',
        ),
        CheckConstraint(
            "stock_status IN ('in_stock','out_of_stock','limited')",
            name='ck_marketplace_products_stock_status',
        ),
        CheckConstraint(
            "status IN ('draft','active','paused','rejected')",
            name='ck_marketplace_products_status',
        ),
        Index(
            'ix_marketplace_products_active_cat',
            'category',
            postgresql_where=text("deleted_at IS NULL AND status = 'active'"),
        ),
    )


class MarketplaceCart(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'marketplace_carts'

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, unique=True
    )


class MarketplaceCartItem(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'marketplace_cart_items'

    cart_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('marketplace_carts.id', ondelete='CASCADE'), nullable=False, index=True
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('marketplace_products.id', ondelete='CASCADE'), nullable=False
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        UniqueConstraint('cart_id', 'product_id', name='uq_marketplace_cart_product'),
        CheckConstraint('quantity > 0', name='ck_marketplace_cart_qty'),
    )


class MarketplaceCheckout(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'marketplace_checkouts'

    buyer_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    delivery_phone: Mapped[str] = mapped_column(String(16), nullable=False)
    delivery_note: Mapped[str] = mapped_column(Text, nullable=False, server_default='')
    subtotal_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    tax_paise: Mapped[int] = mapped_column(Integer, nullable=False, server_default='0')
    total_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, server_default='INR')
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    gateway_order_id: Mapped[str | None] = mapped_column(String(120))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint('idempotency_key', name='uq_marketplace_checkouts_idempotency'),
        CheckConstraint(
            "status IN ('pending_payment','paid','cancelled','refunded')",
            name='ck_marketplace_checkouts_status',
        ),
    )


class MarketplacePayment(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'marketplace_payments'

    checkout_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('marketplace_checkouts.id', ondelete='CASCADE'), nullable=False, unique=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    amount_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, server_default='INR')
    gateway_order_id: Mapped[str | None] = mapped_column(String(120), index=True)
    gateway_payment_id: Mapped[str | None] = mapped_column(String(120))
    payment_method: Mapped[str | None] = mapped_column(String(32))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_reason: Mapped[str | None] = mapped_column(String(240))

    __table_args__ = (
        CheckConstraint(
            "status IN ('created','pending','captured','failed','refunded')",
            name='ck_marketplace_payments_status',
        ),
    )


class MarketplaceOrder(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'marketplace_orders'

    buyer_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True
    )
    checkout_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey('marketplace_checkouts.id', ondelete='SET NULL'), index=True
    )
    seller_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='SET NULL'), index=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    delivery_phone: Mapped[str] = mapped_column(String(16), nullable=False)
    delivery_note: Mapped[str] = mapped_column(Text, nullable=False, server_default='')
    subtotal_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    tax_paise: Mapped[int] = mapped_column(Integer, nullable=False, server_default='0')
    total_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, server_default='INR')
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    gateway_order_id: Mapped[str | None] = mapped_column(String(120))
    gateway_payment_id: Mapped[str | None] = mapped_column(String(120))
    payment_method: Mapped[str | None] = mapped_column(String(32))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint('idempotency_key', name='uq_marketplace_orders_idempotency'),
        CheckConstraint(
            "status IN ("
            "'pending_payment','paid','accepted','shipped','delivered',"
            "'completed','cancelled','refunded'"
            ")",
            name='ck_marketplace_orders_status',
        ),
        CheckConstraint('subtotal_paise >= 0', name='ck_marketplace_orders_subtotal'),
        CheckConstraint('tax_paise >= 0', name='ck_marketplace_orders_tax'),
        CheckConstraint('total_paise >= 0', name='ck_marketplace_orders_total'),
        Index('ix_marketplace_orders_buyer_status', 'buyer_user_id', 'status'),
    )


class MarketplaceSettlement(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'marketplace_settlements'

    order_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('marketplace_orders.id', ondelete='CASCADE'), nullable=False
    )
    seller_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='CASCADE'), nullable=False
    )
    gross_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    fee_paise: Mapped[int] = mapped_column(Integer, nullable=False, server_default='0')
    net_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    hold_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(String(500))

    __table_args__ = (
        UniqueConstraint('order_id', 'seller_user_id', name='uq_marketplace_settlements_order_seller'),
        CheckConstraint(
            "status IN ('held','payable','paid','failed','reversed')",
            name='ck_marketplace_settlements_status',
        ),
        Index('ix_marketplace_settlements_seller_status', 'seller_user_id', 'status'),
    )


class MarketplaceNotification(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'marketplace_notifications'

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True
    )
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(String(1000), nullable=False)
    order_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey('marketplace_orders.id', ondelete='SET NULL')
    )
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index('ix_marketplace_notifications_user', 'user_id', 'read_at'),)


class MarketplaceOrderItem(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = 'marketplace_order_items'

    order_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('marketplace_orders.id', ondelete='CASCADE'), nullable=False, index=True
    )
    product_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey('marketplace_products.id', ondelete='SET NULL')
    )
    seller_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='SET NULL'), index=True
    )
    product_name: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    unit: Mapped[str] = mapped_column(String(64), nullable=False)
    picture_key: Mapped[str] = mapped_column(String(64), nullable=False, server_default='sack')
    dealer_name: Mapped[str] = mapped_column(String(200), nullable=False)
    unit_price_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    line_total_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    seller_status: Mapped[str] = mapped_column(String(32), nullable=False, server_default='paid')

    __table_args__ = (
        CheckConstraint('quantity > 0', name='ck_marketplace_order_items_qty'),
        CheckConstraint('unit_price_paise >= 0', name='ck_marketplace_order_items_price'),
        CheckConstraint('line_total_paise >= 0', name='ck_marketplace_order_items_total'),
        CheckConstraint(
            "seller_status IN ('paid','accepted','confirmed','shipped','delivered','cancelled','refunded')",
            name='ck_marketplace_order_items_seller_status',
        ),
    )
