from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.deps import CurrentUserData
from app.core.exceptions import AppError, ConflictError, ForbiddenError, NotFoundError
from app.db.models.marketplace import (
    MarketplaceCartItem,
    MarketplaceOrder,
    MarketplaceOrderItem,
    MarketplaceProduct,
)
from app.modules.marketplace.constants import (
    CHECKOUT_TTL_MINUTES,
    MARKETPLACE_CATEGORIES,
    MARKETPLACE_GST_BPS,
    OrderStatus,
    ProductStatus,
    SellerLineStatus,
    StockStatus,
    compute_gst,
    inr_to_paise,
    paise_to_inr,
    stock_label,
)
from app.modules.marketplace.repository import MarketplaceRepository
from app.modules.marketplace.schemas import (
    CartLineResponse,
    CartResponse,
    CartSetQtyRequest,
    CartUpsertRequest,
    CheckoutRequest,
    CheckoutResponse,
    CheckoutVerifyRequest,
    OrderItemResponse,
    OrderListResponse,
    OrderResponse,
    ProductListResponse,
    ProductResponse,
    SellerProductCreateRequest,
    SellerProductUpdateRequest,
)
from app.modules.platform_billing.provider import get_payment_provider

log = structlog.get_logger()


class MarketplaceService:
    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self._db = db
        self._s = settings
        self._repo = MarketplaceRepository(db)
        self._pay = get_payment_provider(settings)

    def _to_product(self, row: MarketplaceProduct) -> ProductResponse:
        return ProductResponse(
            id=row.id,
            name=row.name,
            category=row.category,
            description=row.description or '',
            price=paise_to_inr(row.price_paise),
            unit=row.unit,
            rating=row.rating,
            stock=stock_label(row.stock_status, row.stock_qty),
            stock_qty=row.stock_qty,
            picture=row.picture_key,
            image_url=row.image_url,
            dealer_name=row.dealer_name,
            dealer_phone=row.dealer_phone,
            status=row.status,
            seller_user_id=row.seller_user_id,
        )

    async def list_categories(self) -> list[str]:
        return list(MARKETPLACE_CATEGORIES)

    async def list_catalogue(
        self,
        *,
        q: str | None,
        category: str | None,
        seller_id: uuid.UUID | None,
        limit: int,
        offset: int,
    ) -> ProductListResponse:
        rows, total = await self._repo.list_products(
            q=q,
            category=category,
            seller_id=seller_id,
            status=None,
            active_only=True,
            limit=limit,
            offset=offset,
        )
        return ProductListResponse(
            items=[self._to_product(r) for r in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def get_product(self, product_id: uuid.UUID) -> ProductResponse:
        row = await self._repo.get_product(product_id)
        if row is None or row.status != ProductStatus.ACTIVE:
            raise NotFoundError('Product not found', code='product_not_found')
        return self._to_product(row)

    async def _require_seller(self, user: CurrentUserData) -> None:
        if user.role in {'admin', 'super_admin'}:
            return
        if 'marketplace:write' not in user.permission_codes:
            raise ForbiddenError('Missing permission', code='permission_required')
        if not await self._repo.has_advance_plan(user.user_id):
            raise ForbiddenError(
                'Selling requires an active Advance plan',
                code='advance_plan_required',
            )

    async def list_seller_products(
        self, user: CurrentUserData, *, limit: int, offset: int
    ) -> ProductListResponse:
        await self._require_seller(user)
        rows, total = await self._repo.list_products(
            q=None,
            category=None,
            seller_id=user.user_id,
            status=None,
            active_only=False,
            limit=limit,
            offset=offset,
        )
        return ProductListResponse(
            items=[self._to_product(r) for r in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def create_seller_product(
        self, user: CurrentUserData, payload: SellerProductCreateRequest
    ) -> ProductResponse:
        await self._require_seller(user)
        stock_status = (
            StockStatus.OUT_OF_STOCK
            if payload.stock_qty <= 0
            else StockStatus.LIMITED
            if payload.stock_qty <= 10
            else StockStatus.IN_STOCK
        )
        row = MarketplaceProduct(
            seller_user_id=user.user_id,
            name=payload.name.strip(),
            category=payload.category,
            description=payload.description.strip(),
            price_paise=inr_to_paise(payload.price),
            unit=payload.unit.strip(),
            picture_key=payload.picture.strip() or 'sack',
            image_url=payload.image_url,
            stock_qty=payload.stock_qty,
            stock_status=stock_status,
            dealer_name=payload.dealer_name.strip(),
            dealer_phone=payload.dealer_phone.strip(),
            status=payload.status,
        )
        await self._repo.add_product(row)
        await self._db.commit()
        return self._to_product(row)

    async def update_seller_product(
        self, user: CurrentUserData, product_id: uuid.UUID, payload: SellerProductUpdateRequest
    ) -> ProductResponse:
        await self._require_seller(user)
        row = await self._repo.get_product(product_id)
        if row is None or row.seller_user_id != user.user_id:
            raise NotFoundError('Product not found', code='product_not_found')
        data = payload.model_dump(exclude_unset=True)
        if 'price' in data and data['price'] is not None:
            row.price_paise = inr_to_paise(float(data.pop('price')))
        if 'picture' in data and data['picture'] is not None:
            row.picture_key = str(data.pop('picture'))
        for key, value in data.items():
            if value is not None and hasattr(row, key):
                setattr(row, key, value.strip() if isinstance(value, str) else value)
        if payload.stock_qty is not None:
            row.stock_status = (
                StockStatus.OUT_OF_STOCK
                if row.stock_qty <= 0
                else StockStatus.LIMITED
                if row.stock_qty <= 10
                else StockStatus.IN_STOCK
            )
        await self._db.commit()
        await self._db.refresh(row)
        return self._to_product(row)

    async def delete_seller_product(self, user: CurrentUserData, product_id: uuid.UUID) -> None:
        await self._require_seller(user)
        row = await self._repo.get_product(product_id)
        if row is None or row.seller_user_id != user.user_id:
            raise NotFoundError('Product not found', code='product_not_found')
        row.deleted_at = datetime.now(UTC)
        row.status = ProductStatus.PAUSED
        await self._db.commit()

    async def get_cart(self, user: CurrentUserData) -> CartResponse:
        cart = await self._repo.get_or_create_cart(user.user_id)
        pairs = await self._repo.cart_items(cart.id)
        return self._cart_response(pairs)

    def _cart_response(self, pairs: list[tuple[MarketplaceCartItem, MarketplaceProduct]]) -> CartResponse:
        lines: list[CartLineResponse] = []
        subtotal = 0
        count = 0
        for item, product in pairs:
            line_paise = product.price_paise * item.quantity
            subtotal += line_paise
            count += item.quantity
            lines.append(
                CartLineResponse(
                    product_id=product.id,
                    name=product.name,
                    category=product.category,
                    unit=product.unit,
                    price=paise_to_inr(product.price_paise),
                    picture=product.picture_key,
                    dealer_name=product.dealer_name,
                    quantity=item.quantity,
                    line_total=paise_to_inr(line_paise),
                )
            )
        tax, total = compute_gst(subtotal)
        return CartResponse(
            items=lines,
            item_count=count,
            subtotal=paise_to_inr(subtotal),
            tax=paise_to_inr(tax),
            total=paise_to_inr(total),
            gst_percent=MARKETPLACE_GST_BPS / 100,
        )

    async def upsert_cart_item(self, user: CurrentUserData, payload: CartUpsertRequest) -> CartResponse:
        product = await self._repo.get_product(payload.product_id)
        if product is None or product.status != ProductStatus.ACTIVE:
            raise NotFoundError('Product not found', code='product_not_found')
        if product.stock_qty < payload.quantity or product.stock_status == StockStatus.OUT_OF_STOCK:
            raise ConflictError('Not enough stock', code='insufficient_stock')
        cart = await self._repo.get_or_create_cart(user.user_id)
        item = await self._repo.get_cart_item(cart.id, product.id)
        if item is None:
            self._db.add(
                MarketplaceCartItem(cart_id=cart.id, product_id=product.id, quantity=payload.quantity)
            )
        else:
            item.quantity = payload.quantity
        await self._db.commit()
        return await self.get_cart(user)

    async def set_cart_qty(
        self, user: CurrentUserData, product_id: uuid.UUID, payload: CartSetQtyRequest
    ) -> CartResponse:
        cart = await self._repo.get_or_create_cart(user.user_id)
        item = await self._repo.get_cart_item(cart.id, product_id)
        if item is None:
            if payload.quantity == 0:
                return await self.get_cart(user)
            raise NotFoundError('Cart line not found', code='cart_line_not_found')
        if payload.quantity == 0:
            await self._db.delete(item)
        else:
            product = await self._repo.get_product(product_id)
            if product is None or product.stock_qty < payload.quantity:
                raise ConflictError('Not enough stock', code='insufficient_stock')
            item.quantity = payload.quantity
        await self._db.commit()
        return await self.get_cart(user)

    async def remove_cart_item(self, user: CurrentUserData, product_id: uuid.UUID) -> CartResponse:
        return await self.set_cart_qty(user, product_id, CartSetQtyRequest(quantity=0))

    async def clear_cart(self, user: CurrentUserData) -> CartResponse:
        cart = await self._repo.get_or_create_cart(user.user_id)
        await self._repo.clear_cart(cart.id)
        await self._db.commit()
        return await self.get_cart(user)

    async def checkout(self, user: CurrentUserData, payload: CheckoutRequest) -> CheckoutResponse:
        existing = await self._repo.get_order_by_idempotency(payload.idempotency_key)
        if existing is not None:
            return await self._checkout_response(existing)

        cart = await self._repo.get_or_create_cart(user.user_id)
        pairs = await self._repo.cart_items(cart.id)
        if not pairs:
            raise AppError('Cart is empty', code='cart_empty')

        subtotal = 0
        for item, product in pairs:
            if product.status != ProductStatus.ACTIVE:
                raise ConflictError(f'{product.name} is unavailable', code='product_unavailable')
            if product.stock_qty < item.quantity:
                raise ConflictError(f'Not enough stock for {product.name}', code='insufficient_stock')
            subtotal += product.price_paise * item.quantity
        tax, total = compute_gst(subtotal)
        gw = self._pay.create_order(amount_paise=total, receipt=str(uuid.uuid4()))
        order = MarketplaceOrder(
            buyer_user_id=user.user_id,
            status=OrderStatus.PENDING_PAYMENT,
            delivery_phone=payload.phone.strip(),
            delivery_note=payload.delivery_note.strip(),
            subtotal_paise=subtotal,
            tax_paise=tax,
            total_paise=total,
            idempotency_key=payload.idempotency_key,
            gateway_order_id=gw.gateway_order_id,
            expires_at=datetime.now(UTC) + timedelta(minutes=CHECKOUT_TTL_MINUTES),
        )
        self._db.add(order)
        await self._db.flush()
        for item, product in pairs:
            self._db.add(
                MarketplaceOrderItem(
                    order_id=order.id,
                    product_id=product.id,
                    seller_user_id=product.seller_user_id,
                    product_name=product.name,
                    category=product.category,
                    unit=product.unit,
                    picture_key=product.picture_key,
                    dealer_name=product.dealer_name,
                    unit_price_paise=product.price_paise,
                    quantity=item.quantity,
                    line_total_paise=product.price_paise * item.quantity,
                    seller_status=SellerLineStatus.PAID,
                )
            )
        await self._db.commit()
        log.info('marketplace_checkout_started', order_id=str(order.id), user_id=str(user.user_id))
        return await self._checkout_response(order)

    async def _checkout_response(self, order: MarketplaceOrder) -> CheckoutResponse:
        mock = getattr(self._pay, 'mock_mode', True)
        return CheckoutResponse(
            order_id=order.id,
            total_paise=order.total_paise,
            currency=order.currency,
            razorpay_order_id=order.gateway_order_id or '',
            razorpay_key_id=self._s.razorpay_key_id or 'rzp_mock',
            mock_mode=bool(mock),
            expires_at=order.expires_at,
            subtotal=paise_to_inr(order.subtotal_paise),
            tax=paise_to_inr(order.tax_paise),
            total=paise_to_inr(order.total_paise),
        )

    async def verify_checkout(
        self, user: CurrentUserData, payload: CheckoutVerifyRequest
    ) -> OrderResponse:
        order = await self._repo.get_order(payload.order_id)
        if order is None or order.buyer_user_id != user.user_id:
            raise NotFoundError('Order not found', code='order_not_found')
        if order.status == OrderStatus.PAID or order.status in {
            OrderStatus.CONFIRMED,
            OrderStatus.DELIVERED,
        }:
            return await self._order_response(order)
        if order.status != OrderStatus.PENDING_PAYMENT:
            raise ConflictError('Order cannot be paid', code='order_not_payable')
        if order.expires_at and order.expires_at < datetime.now(UTC):
            order.status = OrderStatus.CANCELLED
            await self._db.commit()
            raise ConflictError('Checkout expired', code='checkout_expired')

        gw_order = payload.razorpay_order_id or order.gateway_order_id or ''
        ok = self._pay.verify_payment_signature(
            order_id=gw_order,
            payment_id=payload.razorpay_payment_id,
            signature=payload.razorpay_signature,
        )
        if not ok:
            raise AppError('Payment verification failed', code='payment_invalid')

        items = await self._repo.order_items(order.id)
        for line in items:
            if line.product_id is None:
                continue
            product = await self._repo.get_product(line.product_id)
            if product is None or product.stock_qty < line.quantity:
                raise ConflictError(
                    f'Not enough stock for {line.product_name}',
                    code='insufficient_stock',
                )
            product.stock_qty -= line.quantity
            product.stock_status = (
                StockStatus.OUT_OF_STOCK
                if product.stock_qty <= 0
                else StockStatus.LIMITED
                if product.stock_qty <= 10
                else StockStatus.IN_STOCK
            )

        order.status = OrderStatus.PAID
        order.gateway_payment_id = payload.razorpay_payment_id
        order.payment_method = payload.payment_method
        order.paid_at = datetime.now(UTC)
        cart = await self._repo.get_or_create_cart(user.user_id)
        await self._repo.clear_cart(cart.id)
        await self._db.commit()
        log.info('marketplace_order_paid', order_id=str(order.id), user_id=str(user.user_id))
        return await self._order_response(order)

    async def _order_response(self, order: MarketplaceOrder) -> OrderResponse:
        items = await self._repo.order_items(order.id)
        mapped = [
            OrderItemResponse(
                product_id=i.product_id,
                name=i.product_name,
                category=i.category,
                unit=i.unit,
                price=paise_to_inr(i.unit_price_paise),
                picture=i.picture_key,
                dealer_name=i.dealer_name,
                quantity=i.quantity,
                line_total=paise_to_inr(i.line_total_paise),
                seller_user_id=i.seller_user_id,
                seller_status=i.seller_status,
            )
            for i in items
        ]
        ui_status = order.status
        if ui_status == OrderStatus.PENDING_PAYMENT:
            ui_status = 'placed'
        return OrderResponse(
            id=order.id,
            user_id=order.buyer_user_id,
            created_at=order.created_at,
            status=ui_status,
            delivery_note=order.delivery_note,
            phone=order.delivery_phone,
            items=mapped,
            item_count=sum(i.quantity for i in items),
            subtotal=paise_to_inr(order.subtotal_paise),
            tax=paise_to_inr(order.tax_paise),
            total=paise_to_inr(order.total_paise),
            payment_id=order.gateway_payment_id,
            payment_method=order.payment_method,
        )

    async def list_buyer_orders(
        self, user: CurrentUserData, *, limit: int, offset: int
    ) -> OrderListResponse:
        rows, total = await self._repo.list_buyer_orders(user.user_id, limit=limit, offset=offset)
        items = [await self._order_response(r) for r in rows]
        return OrderListResponse(items=items, total=total)

    async def get_buyer_order(self, user: CurrentUserData, order_id: uuid.UUID) -> OrderResponse:
        order = await self._repo.get_order(order_id)
        if order is None or order.buyer_user_id != user.user_id:
            raise NotFoundError('Order not found', code='order_not_found')
        return await self._order_response(order)

    async def list_seller_orders(
        self, user: CurrentUserData, *, limit: int, offset: int
    ) -> OrderListResponse:
        await self._require_seller(user)
        rows, total = await self._repo.list_seller_orders(user.user_id, limit=limit, offset=offset)
        items = []
        for order in rows:
            full = await self._order_response(order)
            full.items = [i for i in full.items if i.seller_user_id == user.user_id]
            full.item_count = sum(i.quantity for i in full.items)
            items.append(full)
        return OrderListResponse(items=items, total=total)

    async def update_seller_order_status(
        self, user: CurrentUserData, order_id: uuid.UUID, status: str
    ) -> OrderResponse:
        await self._require_seller(user)
        order = await self._repo.get_order(order_id)
        if order is None:
            raise NotFoundError('Order not found', code='order_not_found')
        items = await self._repo.order_items(order_id)
        mine = [i for i in items if i.seller_user_id == user.user_id]
        if not mine:
            raise ForbiddenError('Not your order', code='not_seller')
        for line in mine:
            line.seller_status = status
        # Roll up order status when all seller lines match
        all_items = await self._repo.order_items(order_id)
        if all(i.seller_status == SellerLineStatus.DELIVERED for i in all_items):
            order.status = OrderStatus.DELIVERED
        elif all(
            i.seller_status in {SellerLineStatus.CONFIRMED, SellerLineStatus.DELIVERED}
            for i in all_items
        ):
            order.status = OrderStatus.CONFIRMED
        await self._db.commit()
        return await self._order_response(order)

    async def admin_list_products(
        self, *, status: str | None, limit: int, offset: int
    ) -> ProductListResponse:
        rows, total = await self._repo.list_products(
            q=None,
            category=None,
            seller_id=None,
            status=status,
            active_only=False,
            limit=limit,
            offset=offset,
        )
        return ProductListResponse(
            items=[self._to_product(r) for r in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def admin_set_status(self, product_id: uuid.UUID, status: str) -> ProductResponse:
        row = await self._repo.get_product(product_id)
        if row is None:
            raise NotFoundError('Product not found', code='product_not_found')
        row.status = status
        await self._db.commit()
        await self._db.refresh(row)
        return self._to_product(row)
