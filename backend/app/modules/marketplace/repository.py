from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import Select, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.marketplace import (
    MarketplaceCart,
    MarketplaceCartItem,
    MarketplaceCheckout,
    MarketplaceNotification,
    MarketplaceOrder,
    MarketplaceOrderItem,
    MarketplacePayment,
    MarketplaceProduct,
    MarketplaceSettlement,
)
from app.db.models.platform_billing import PlatformPlan, PlatformSubscription
from app.modules.marketplace.constants import ADVANCE_PLAN_CODE, OrderStatus, ProductStatus


class MarketplaceRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def list_products(
        self,
        *,
        q: str | None,
        category: str | None,
        seller_id: uuid.UUID | None,
        status: str | None,
        active_only: bool,
        limit: int,
        offset: int,
        include_deleted: bool = False,
    ) -> tuple[list[MarketplaceProduct], int]:
        stmt: Select = select(MarketplaceProduct)
        count_stmt = select(func.count()).select_from(MarketplaceProduct)
        if not include_deleted:
            stmt = stmt.where(MarketplaceProduct.deleted_at.is_(None))
            count_stmt = count_stmt.where(MarketplaceProduct.deleted_at.is_(None))
        if active_only:
            stmt = stmt.where(MarketplaceProduct.status == ProductStatus.ACTIVE)
            count_stmt = count_stmt.where(MarketplaceProduct.status == ProductStatus.ACTIVE)
        elif status:
            stmt = stmt.where(MarketplaceProduct.status == status)
            count_stmt = count_stmt.where(MarketplaceProduct.status == status)
        if category and category != 'All':
            stmt = stmt.where(MarketplaceProduct.category == category)
            count_stmt = count_stmt.where(MarketplaceProduct.category == category)
        if seller_id is not None:
            stmt = stmt.where(MarketplaceProduct.seller_user_id == seller_id)
            count_stmt = count_stmt.where(MarketplaceProduct.seller_user_id == seller_id)
        if q:
            like = f'%{q.strip()}%'
            filt = or_(
                MarketplaceProduct.name.ilike(like),
                MarketplaceProduct.description.ilike(like),
                MarketplaceProduct.dealer_name.ilike(like),
                MarketplaceProduct.category.ilike(like),
            )
            stmt = stmt.where(filt)
            count_stmt = count_stmt.where(filt)
        total = int((await self._db.execute(count_stmt)).scalar_one())
        rows = (
            await self._db.execute(
                stmt.order_by(MarketplaceProduct.created_at.desc()).limit(limit).offset(offset)
            )
        ).scalars().all()
        return list(rows), total

    async def get_product(self, product_id: uuid.UUID) -> MarketplaceProduct | None:
        return (
            await self._db.execute(
                select(MarketplaceProduct).where(
                    MarketplaceProduct.id == product_id,
                    MarketplaceProduct.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()

    async def add_product(self, product: MarketplaceProduct) -> MarketplaceProduct:
        self._db.add(product)
        await self._db.flush()
        return product

    async def get_or_create_cart(self, user_id: uuid.UUID) -> MarketplaceCart:
        cart = (
            await self._db.execute(select(MarketplaceCart).where(MarketplaceCart.user_id == user_id))
        ).scalar_one_or_none()
        if cart is None:
            cart = MarketplaceCart(user_id=user_id)
            self._db.add(cart)
            await self._db.flush()
        return cart

    async def cart_items(self, cart_id: uuid.UUID) -> list[tuple[MarketplaceCartItem, MarketplaceProduct]]:
        rows = (
            await self._db.execute(
                select(MarketplaceCartItem, MarketplaceProduct)
                .join(MarketplaceProduct, MarketplaceProduct.id == MarketplaceCartItem.product_id)
                .where(
                    MarketplaceCartItem.cart_id == cart_id,
                    MarketplaceProduct.deleted_at.is_(None),
                )
                .order_by(MarketplaceCartItem.created_at.asc())
            )
        ).all()
        return [(item, product) for item, product in rows]

    async def get_cart_item(self, cart_id: uuid.UUID, product_id: uuid.UUID) -> MarketplaceCartItem | None:
        return (
            await self._db.execute(
                select(MarketplaceCartItem).where(
                    MarketplaceCartItem.cart_id == cart_id,
                    MarketplaceCartItem.product_id == product_id,
                )
            )
        ).scalar_one_or_none()

    async def clear_cart(self, cart_id: uuid.UUID) -> None:
        items = (
            await self._db.execute(
                select(MarketplaceCartItem).where(MarketplaceCartItem.cart_id == cart_id)
            )
        ).scalars().all()
        for item in items:
            await self._db.delete(item)
        await self._db.flush()

    async def get_order_by_idempotency(self, key: str) -> MarketplaceOrder | None:
        return (
            await self._db.execute(
                select(MarketplaceOrder).where(MarketplaceOrder.idempotency_key == key)
            )
        ).scalar_one_or_none()

    async def get_checkout_by_idempotency(self, key: str) -> MarketplaceCheckout | None:
        return (
            await self._db.execute(
                select(MarketplaceCheckout).where(MarketplaceCheckout.idempotency_key == key)
            )
        ).scalar_one_or_none()

    async def get_checkout(self, checkout_id: uuid.UUID) -> MarketplaceCheckout | None:
        return (
            await self._db.execute(
                select(MarketplaceCheckout).where(MarketplaceCheckout.id == checkout_id)
            )
        ).scalar_one_or_none()

    async def get_payment_by_checkout(self, checkout_id: uuid.UUID) -> MarketplacePayment | None:
        return (
            await self._db.execute(
                select(MarketplacePayment).where(MarketplacePayment.checkout_id == checkout_id)
            )
        ).scalar_one_or_none()

    async def get_payment_by_gateway_order(self, gateway_order_id: str) -> MarketplacePayment | None:
        return (
            await self._db.execute(
                select(MarketplacePayment).where(
                    MarketplacePayment.gateway_order_id == gateway_order_id
                )
            )
        ).scalar_one_or_none()

    async def orders_for_checkout(self, checkout_id: uuid.UUID) -> list[MarketplaceOrder]:
        return list(
            (
                await self._db.execute(
                    select(MarketplaceOrder)
                    .where(MarketplaceOrder.checkout_id == checkout_id)
                    .order_by(MarketplaceOrder.created_at.asc())
                )
            ).scalars().all()
        )

    async def get_order(self, order_id: uuid.UUID) -> MarketplaceOrder | None:
        return (
            await self._db.execute(select(MarketplaceOrder).where(MarketplaceOrder.id == order_id))
        ).scalar_one_or_none()

    async def list_settlements(
        self,
        *,
        seller_id: uuid.UUID | None,
        status: str | None,
        limit: int,
        offset: int,
    ) -> tuple[list[MarketplaceSettlement], int]:
        stmt = select(MarketplaceSettlement)
        count_stmt = select(func.count()).select_from(MarketplaceSettlement)
        if seller_id is not None:
            stmt = stmt.where(MarketplaceSettlement.seller_user_id == seller_id)
            count_stmt = count_stmt.where(MarketplaceSettlement.seller_user_id == seller_id)
        if status:
            stmt = stmt.where(MarketplaceSettlement.status == status)
            count_stmt = count_stmt.where(MarketplaceSettlement.status == status)
        total = int((await self._db.execute(count_stmt)).scalar_one())
        rows = (
            await self._db.execute(
                stmt.order_by(MarketplaceSettlement.created_at.desc()).limit(limit).offset(offset)
            )
        ).scalars().all()
        return list(rows), total

    async def get_settlement(self, settlement_id: uuid.UUID) -> MarketplaceSettlement | None:
        return (
            await self._db.execute(
                select(MarketplaceSettlement).where(MarketplaceSettlement.id == settlement_id)
            )
        ).scalar_one_or_none()

    async def get_settlement_for_order(
        self, order_id: uuid.UUID, seller_id: uuid.UUID
    ) -> MarketplaceSettlement | None:
        return (
            await self._db.execute(
                select(MarketplaceSettlement).where(
                    MarketplaceSettlement.order_id == order_id,
                    MarketplaceSettlement.seller_user_id == seller_id,
                )
            )
        ).scalar_one_or_none()

    async def get_notification(
        self, notification_id: uuid.UUID, user_id: uuid.UUID
    ) -> MarketplaceNotification | None:
        return (
            await self._db.execute(
                select(MarketplaceNotification).where(
                    MarketplaceNotification.id == notification_id,
                    MarketplaceNotification.user_id == user_id,
                )
            )
        ).scalar_one_or_none()

    async def list_notifications(
        self, user_id: uuid.UUID, *, limit: int, offset: int, unread_only: bool = False
    ) -> tuple[list[MarketplaceNotification], int]:
        stmt = select(MarketplaceNotification).where(MarketplaceNotification.user_id == user_id)
        count_stmt = select(func.count()).select_from(MarketplaceNotification).where(
            MarketplaceNotification.user_id == user_id
        )
        if unread_only:
            stmt = stmt.where(MarketplaceNotification.read_at.is_(None))
            count_stmt = count_stmt.where(MarketplaceNotification.read_at.is_(None))
        total = int((await self._db.execute(count_stmt)).scalar_one())
        rows = (
            await self._db.execute(
                stmt.order_by(MarketplaceNotification.created_at.desc()).limit(limit).offset(offset)
            )
        ).scalars().all()
        return list(rows), total

    async def unread_notification_count(self, user_id: uuid.UUID) -> int:
        return int(
            (
                await self._db.execute(
                    select(func.count())
                    .select_from(MarketplaceNotification)
                    .where(
                        MarketplaceNotification.user_id == user_id,
                        MarketplaceNotification.read_at.is_(None),
                    )
                )
            ).scalar_one()
        )

    async def list_stale_pending_payments(self, older_than: datetime) -> list[MarketplacePayment]:
        return list(
            (
                await self._db.execute(
                    select(MarketplacePayment)
                    .join(MarketplaceCheckout, MarketplaceCheckout.id == MarketplacePayment.checkout_id)
                    .where(
                        MarketplacePayment.status.in_(('created', 'pending')),
                        MarketplaceCheckout.expires_at.is_not(None),
                        MarketplaceCheckout.expires_at < older_than,
                    )
                    .limit(100)
                )
            ).scalars().all()
        )

    async def order_items(self, order_id: uuid.UUID) -> list[MarketplaceOrderItem]:
        return list(
            (
                await self._db.execute(
                    select(MarketplaceOrderItem)
                    .where(MarketplaceOrderItem.order_id == order_id)
                    .order_by(MarketplaceOrderItem.created_at.asc())
                )
            ).scalars().all()
        )

    async def list_buyer_orders(
        self, buyer_id: uuid.UUID, *, limit: int, offset: int
    ) -> tuple[list[MarketplaceOrder], int]:
        paid_filter = (
            MarketplaceOrder.buyer_user_id == buyer_id,
            MarketplaceOrder.status != OrderStatus.PENDING_PAYMENT,
        )
        total = int(
            (
                await self._db.execute(
                    select(func.count()).select_from(MarketplaceOrder).where(*paid_filter)
                )
            ).scalar_one()
        )
        rows = (
            await self._db.execute(
                select(MarketplaceOrder)
                .where(*paid_filter)
                .order_by(MarketplaceOrder.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        ).scalars().all()
        return list(rows), total

    async def list_seller_orders(
        self, seller_id: uuid.UUID, *, limit: int, offset: int
    ) -> tuple[list[MarketplaceOrder], int]:
        order_ids = (
            select(MarketplaceOrderItem.order_id)
            .where(MarketplaceOrderItem.seller_user_id == seller_id)
            .distinct()
            .subquery()
        )
        total = int(
            (
                await self._db.execute(
                    select(func.count()).select_from(MarketplaceOrder).where(
                        MarketplaceOrder.id.in_(select(order_ids.c.order_id)),
                        MarketplaceOrder.status != OrderStatus.PENDING_PAYMENT,
                    )
                )
            ).scalar_one()
        )
        rows = (
            await self._db.execute(
                select(MarketplaceOrder)
                .where(
                    MarketplaceOrder.id.in_(select(order_ids.c.order_id)),
                    MarketplaceOrder.status != OrderStatus.PENDING_PAYMENT,
                )
                .order_by(MarketplaceOrder.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        ).scalars().all()
        return list(rows), total

    async def decrement_stock(self, product_id: uuid.UUID, qty: int) -> None:
        await self._db.execute(
            update(MarketplaceProduct)
            .where(MarketplaceProduct.id == product_id, MarketplaceProduct.stock_qty >= qty)
            .values(
                stock_qty=MarketplaceProduct.stock_qty - qty,
                stock_status=func.case(
                    (MarketplaceProduct.stock_qty - qty <= 0, 'out_of_stock'),
                    (MarketplaceProduct.stock_qty - qty <= 10, 'limited'),
                    else_='in_stock',
                ),
            )
        )

    async def has_advance_plan(self, user_id: uuid.UUID) -> bool:
        now = datetime.now(UTC)
        row = (
            await self._db.execute(
                select(PlatformSubscription.id)
                .join(PlatformPlan, PlatformPlan.id == PlatformSubscription.plan_id)
                .where(
                    PlatformSubscription.user_id == user_id,
                    PlatformSubscription.status.in_(('active', 'trialing')),
                    PlatformPlan.code == ADVANCE_PLAN_CODE,
                    PlatformPlan.deleted_at.is_(None),
                    or_(
                        PlatformSubscription.current_period_end.is_(None),
                        PlatformSubscription.current_period_end >= now,
                    ),
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        return row is not None
