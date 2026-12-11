from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.deps import CurrentUserData
from app.core.exceptions import AppError, ConflictError, ForbiddenError, NotFoundError
from app.db.models.marketplace import (
    MarketplaceCartItem,
    MarketplaceCheckout,
    MarketplaceNotification,
    MarketplaceOrder,
    MarketplaceOrderItem,
    MarketplacePayment,
    MarketplaceProduct,
    MarketplaceSettlement,
)
from app.modules.marketplace.constants import (
    CHECKOUT_TTL_MINUTES,
    MARKETPLACE_CATEGORIES,
    MARKETPLACE_FEE_BPS,
    MARKETPLACE_GST_BPS,
    MARKETPLACE_SETTLEMENT_HOLD_DAYS,
    CheckoutStatus,
    OrderStatus,
    PaymentStatus,
    ProductStatus,
    SellerLineStatus,
    SettlementStatus,
    StockStatus,
    compute_gst,
    compute_platform_fee,
    inr_to_paise,
    normalize_seller_status,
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
    NotificationListResponse,
    NotificationResponse,
    OrderItemResponse,
    OrderListResponse,
    OrderResponse,
    ProductListResponse,
    ProductResponse,
    SellerProductCreateRequest,
    SellerProductUpdateRequest,
    SettlementListResponse,
    SettlementResponse,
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
        existing_checkout = await self._repo.get_checkout_by_idempotency(payload.idempotency_key)
        if existing_checkout is not None:
            return await self._checkout_response(existing_checkout)

        # Legacy single-order idempotency keys still work.
        existing_order = await self._repo.get_order_by_idempotency(payload.idempotency_key)
        if existing_order is not None and existing_order.checkout_id:
            checkout = await self._repo.get_checkout(existing_order.checkout_id)
            if checkout is not None:
                return await self._checkout_response(checkout)

        cart = await self._repo.get_or_create_cart(user.user_id)
        pairs = await self._repo.cart_items(cart.id)
        if not pairs:
            raise AppError('Cart is empty', code='cart_empty')

        by_seller: dict[uuid.UUID | None, list[tuple[MarketplaceCartItem, MarketplaceProduct]]] = (
            defaultdict(list)
        )
        subtotal = 0
        for item, product in pairs:
            if product.status != ProductStatus.ACTIVE:
                raise ConflictError(f'{product.name} is unavailable', code='product_unavailable')
            if product.stock_qty < item.quantity:
                raise ConflictError(f'Not enough stock for {product.name}', code='insufficient_stock')
            subtotal += product.price_paise * item.quantity
            by_seller[product.seller_user_id].append((item, product))

        tax, total = compute_gst(subtotal)
        gw = self._pay.create_order(amount_paise=total, receipt=str(uuid.uuid4()))
        expires = datetime.now(UTC) + timedelta(minutes=CHECKOUT_TTL_MINUTES)
        checkout = MarketplaceCheckout(
            buyer_user_id=user.user_id,
            status=CheckoutStatus.PENDING_PAYMENT,
            delivery_phone=payload.phone.strip(),
            delivery_note=payload.delivery_note.strip(),
            subtotal_paise=subtotal,
            tax_paise=tax,
            total_paise=total,
            idempotency_key=payload.idempotency_key,
            gateway_order_id=gw.gateway_order_id,
            expires_at=expires,
        )
        self._db.add(checkout)
        await self._db.flush()
        self._db.add(
            MarketplacePayment(
                checkout_id=checkout.id,
                status=PaymentStatus.PENDING,
                amount_paise=total,
                gateway_order_id=gw.gateway_order_id,
            )
        )

        seller_keys = list(by_seller.keys())
        for idx, seller_id in enumerate(seller_keys):
            seller_pairs = by_seller[seller_id]
            seller_subtotal = sum(p.price_paise * i.quantity for i, p in seller_pairs)
            seller_tax, seller_total = compute_gst(seller_subtotal)
            order = MarketplaceOrder(
                buyer_user_id=user.user_id,
                checkout_id=checkout.id,
                seller_user_id=seller_id,
                status=OrderStatus.PENDING_PAYMENT,
                delivery_phone=payload.phone.strip(),
                delivery_note=payload.delivery_note.strip(),
                subtotal_paise=seller_subtotal,
                tax_paise=seller_tax,
                total_paise=seller_total,
                idempotency_key=f'{payload.idempotency_key}:{idx}',
                gateway_order_id=gw.gateway_order_id,
                expires_at=expires,
            )
            self._db.add(order)
            await self._db.flush()
            for item, product in seller_pairs:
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
        log.info(
            'marketplace_checkout_started',
            checkout_id=str(checkout.id),
            user_id=str(user.user_id),
            sellers=len(seller_keys),
        )
        return await self._checkout_response(checkout)

    async def _checkout_response(self, checkout: MarketplaceCheckout) -> CheckoutResponse:
        orders = await self._repo.orders_for_checkout(checkout.id)
        payment = await self._repo.get_payment_by_checkout(checkout.id)
        mock = getattr(self._pay, 'mock_mode', True)
        first = orders[0] if orders else None
        return CheckoutResponse(
            order_id=first.id if first else checkout.id,
            checkout_id=checkout.id,
            order_ids=[o.id for o in orders],
            payment_status=payment.status if payment else checkout.status,
            total_paise=checkout.total_paise,
            currency=checkout.currency,
            razorpay_order_id=checkout.gateway_order_id or '',
            razorpay_key_id=self._s.razorpay_key_id or 'rzp_mock',
            mock_mode=bool(mock),
            expires_at=checkout.expires_at,
            subtotal=paise_to_inr(checkout.subtotal_paise),
            tax=paise_to_inr(checkout.tax_paise),
            total=paise_to_inr(checkout.total_paise),
        )

    async def verify_checkout(
        self, user: CurrentUserData, payload: CheckoutVerifyRequest
    ) -> OrderResponse:
        order = await self._repo.get_order(payload.order_id)
        if order is None or order.buyer_user_id != user.user_id:
            raise NotFoundError('Order not found', code='order_not_found')

        checkout = (
            await self._repo.get_checkout(order.checkout_id)
            if order.checkout_id
            else None
        )
        # Legacy single-order checkout (pre v2).
        if checkout is None:
            return await self._verify_legacy_order(user, order, payload)

        if checkout.status == CheckoutStatus.PAID:
            return await self._order_response(order)
        if checkout.status != CheckoutStatus.PENDING_PAYMENT:
            raise ConflictError('Checkout cannot be paid', code='order_not_payable')
        if checkout.expires_at and checkout.expires_at < datetime.now(UTC):
            checkout.status = CheckoutStatus.CANCELLED
            for o in await self._repo.orders_for_checkout(checkout.id):
                o.status = OrderStatus.CANCELLED
            await self._db.commit()
            raise ConflictError('Checkout expired', code='checkout_expired')

        # COD: confirm order without Razorpay capture (online methods stay for later).
        if payload.payment_method == 'cod':
            cod_payment_id = payload.razorpay_payment_id.strip() or f'cod_{checkout.id}'
            await self._capture_checkout_payment(
                checkout,
                gateway_payment_id=cod_payment_id[:120],
                payment_method='cod',
            )
            refreshed = await self._repo.get_order(order.id)
            assert refreshed is not None
            return await self._order_response(refreshed)

        gw_order = payload.razorpay_order_id or checkout.gateway_order_id or ''
        ok = self._pay.verify_payment_signature(
            order_id=gw_order,
            payment_id=payload.razorpay_payment_id,
            signature=payload.razorpay_signature,
        )
        if not ok:
            raise AppError('Payment verification failed', code='payment_invalid')

        await self._capture_checkout_payment(
            checkout,
            gateway_payment_id=payload.razorpay_payment_id,
            payment_method=payload.payment_method,
        )
        refreshed = await self._repo.get_order(order.id)
        assert refreshed is not None
        return await self._order_response(refreshed)

    async def _verify_legacy_order(
        self,
        user: CurrentUserData,
        order: MarketplaceOrder,
        payload: CheckoutVerifyRequest,
    ) -> OrderResponse:
        if order.status in {
            OrderStatus.PAID,
            OrderStatus.ACCEPTED,
            OrderStatus.SHIPPED,
            OrderStatus.DELIVERED,
            OrderStatus.COMPLETED,
        }:
            return await self._order_response(order)
        if order.status != OrderStatus.PENDING_PAYMENT:
            raise ConflictError('Order cannot be paid', code='order_not_payable')
        if order.expires_at and order.expires_at < datetime.now(UTC):
            order.status = OrderStatus.CANCELLED
            await self._db.commit()
            raise ConflictError('Checkout expired', code='checkout_expired')
        if payload.payment_method == 'cod':
            cod_payment_id = payload.razorpay_payment_id.strip() or f'cod_{order.id}'
            await self._apply_paid_to_orders(
                [order],
                gateway_payment_id=cod_payment_id[:120],
                payment_method='cod',
                notify=True,
            )
            cart = await self._repo.get_or_create_cart(user.user_id)
            await self._repo.clear_cart(cart.id)
            await self._db.commit()
            return await self._order_response(order)
        gw_order = payload.razorpay_order_id or order.gateway_order_id or ''
        ok = self._pay.verify_payment_signature(
            order_id=gw_order,
            payment_id=payload.razorpay_payment_id,
            signature=payload.razorpay_signature,
        )
        if not ok:
            raise AppError('Payment verification failed', code='payment_invalid')
        await self._apply_paid_to_orders(
            [order],
            gateway_payment_id=payload.razorpay_payment_id,
            payment_method=payload.payment_method,
            notify=True,
        )
        cart = await self._repo.get_or_create_cart(user.user_id)
        await self._repo.clear_cart(cart.id)
        await self._db.commit()
        return await self._order_response(order)

    async def capture_payment_from_webhook(
        self,
        *,
        gateway_order_id: str,
        gateway_payment_id: str,
        payment_method: str | None = None,
        commit: bool = False,
    ) -> bool:
        """Idempotent webhook path: mark marketplace checkout paid when Razorpay captures."""
        payment = await self._repo.get_payment_by_gateway_order(gateway_order_id)
        if payment is None:
            return False
        checkout = await self._repo.get_checkout(payment.checkout_id)
        if checkout is None:
            return False
        if payment.status == PaymentStatus.CAPTURED or checkout.status == CheckoutStatus.PAID:
            return True
        await self._capture_checkout_payment(
            checkout,
            gateway_payment_id=gateway_payment_id,
            payment_method=payment_method or 'upi',
            commit=commit,
        )
        return True

    async def _capture_checkout_payment(
        self,
        checkout: MarketplaceCheckout,
        *,
        gateway_payment_id: str,
        payment_method: str | None,
        commit: bool = True,
    ) -> None:
        payment = await self._repo.get_payment_by_checkout(checkout.id)
        orders = await self._repo.orders_for_checkout(checkout.id)
        if not orders:
            raise ConflictError('Checkout has no orders', code='checkout_empty')

        await self._apply_paid_to_orders(
            orders,
            gateway_payment_id=gateway_payment_id,
            payment_method=payment_method,
            notify=True,
        )
        if payment is not None:
            payment.status = PaymentStatus.CAPTURED
            payment.gateway_payment_id = gateway_payment_id
            payment.payment_method = payment_method
            payment.paid_at = datetime.now(UTC)
        checkout.status = CheckoutStatus.PAID
        cart = await self._repo.get_or_create_cart(checkout.buyer_user_id)
        await self._repo.clear_cart(cart.id)
        if commit:
            await self._db.commit()
        else:
            await self._db.flush()
        log.info(
            'marketplace_checkout_paid',
            checkout_id=str(checkout.id),
            payment_id=gateway_payment_id,
        )

    async def _apply_paid_to_orders(
        self,
        orders: list[MarketplaceOrder],
        *,
        gateway_payment_id: str,
        payment_method: str | None,
        notify: bool,
    ) -> None:
        now = datetime.now(UTC)
        hold_until = now + timedelta(days=MARKETPLACE_SETTLEMENT_HOLD_DAYS)
        for order in orders:
            if order.status != OrderStatus.PENDING_PAYMENT:
                continue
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
            order.gateway_payment_id = gateway_payment_id
            order.payment_method = payment_method
            order.paid_at = now
            seller_id = order.seller_user_id
            if seller_id is not None:
                fee, net = compute_platform_fee(order.subtotal_paise, MARKETPLACE_FEE_BPS)
                self._db.add(
                    MarketplaceSettlement(
                        order_id=order.id,
                        seller_user_id=seller_id,
                        gross_paise=order.subtotal_paise,
                        fee_paise=fee,
                        net_paise=net,
                        status=SettlementStatus.HELD,
                        hold_until=hold_until,
                    )
                )
                if notify:
                    if payment_method == 'cod':
                        note_body = (
                            f'You have a new COD order '
                            f'({paise_to_inr(order.total_paise):.2f} INR) — collect cash on delivery.'
                        )
                    else:
                        note_body = (
                            f'You have a new paid order ({paise_to_inr(order.total_paise):.2f} INR).'
                        )
                    self._db.add(
                        MarketplaceNotification(
                            user_id=seller_id,
                            type='marketplace_order',
                            title='New marketplace order',
                            body=note_body,
                            order_id=order.id,
                        )
                    )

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
        # COD is confirmed for fulfillment, but cash is not collected yet — never show "paid".
        elif order.payment_method == 'cod' and ui_status == OrderStatus.PAID:
            ui_status = 'cod'
        if order.payment_method == 'cod':
            mapped = [
                item.model_copy(
                    update={
                        'seller_status': 'cod'
                        if item.seller_status == SellerLineStatus.PAID
                        else item.seller_status
                    }
                )
                for item in mapped
            ]
        payment_status = None
        if order.checkout_id:
            payment = await self._repo.get_payment_by_checkout(order.checkout_id)
            payment_status = payment.status if payment else None
            if order.payment_method == 'cod' and payment_status == PaymentStatus.CAPTURED:
                payment_status = 'cod_pending'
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
            checkout_id=order.checkout_id,
            seller_user_id=order.seller_user_id,
            payment_status=payment_status,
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
        status = normalize_seller_status(status)
        order = await self._repo.get_order(order_id)
        if order is None:
            raise NotFoundError('Order not found', code='order_not_found')
        if order.status == OrderStatus.PENDING_PAYMENT:
            raise ConflictError('Order is not paid yet', code='order_not_paid')
        items = await self._repo.order_items(order_id)
        mine = [i for i in items if i.seller_user_id == user.user_id]
        if not mine:
            raise ForbiddenError('Not your order', code='not_seller')
        for line in mine:
            line.seller_status = status

        if status == SellerLineStatus.ACCEPTED:
            order.status = OrderStatus.ACCEPTED
        elif status == SellerLineStatus.SHIPPED:
            order.status = OrderStatus.SHIPPED
        elif status == SellerLineStatus.DELIVERED:
            order.status = OrderStatus.DELIVERED
            await self._release_settlement_hold(order)

        # Notify buyer of fulfillment progress
        self._db.add(
            MarketplaceNotification(
                user_id=order.buyer_user_id,
                type='marketplace_fulfillment',
                title='Order update',
                body=f'Your order is now {status}.',
                order_id=order.id,
            )
        )
        await self._db.commit()
        return await self._order_response(order)

    async def _release_settlement_hold(self, order: MarketplaceOrder) -> None:
        if order.seller_user_id is None:
            return
        rows, _ = await self._repo.list_settlements(
            seller_id=order.seller_user_id, status=SettlementStatus.HELD, limit=50, offset=0
        )
        now = datetime.now(UTC)
        for settlement in rows:
            if settlement.order_id != order.id:
                continue
            settlement.status = SettlementStatus.PAYABLE
            if settlement.hold_until and settlement.hold_until > now:
                settlement.hold_until = now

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

    def _settlement_response(self, row: MarketplaceSettlement) -> SettlementResponse:
        return SettlementResponse(
            id=row.id,
            order_id=row.order_id,
            seller_user_id=row.seller_user_id,
            gross=paise_to_inr(row.gross_paise),
            fee=paise_to_inr(row.fee_paise),
            net=paise_to_inr(row.net_paise),
            status=row.status,
            hold_until=row.hold_until,
            paid_at=row.paid_at,
            notes=row.notes,
        )

    async def list_seller_settlements(
        self, user: CurrentUserData, *, status: str | None, limit: int, offset: int
    ) -> SettlementListResponse:
        await self._require_seller(user)
        rows, total = await self._repo.list_settlements(
            seller_id=user.user_id, status=status, limit=limit, offset=offset
        )
        return SettlementListResponse(
            items=[self._settlement_response(r) for r in rows], total=total
        )

    async def list_admin_settlements(
        self, *, status: str | None, limit: int, offset: int
    ) -> SettlementListResponse:
        rows, total = await self._repo.list_settlements(
            seller_id=None, status=status, limit=limit, offset=offset
        )
        return SettlementListResponse(
            items=[self._settlement_response(r) for r in rows], total=total
        )

    async def mark_settlement_paid(
        self, settlement_id: uuid.UUID, *, notes: str | None = None
    ) -> SettlementResponse:
        row = await self._repo.get_settlement(settlement_id)
        if row is None:
            raise NotFoundError('Settlement not found', code='settlement_not_found')
        if row.status not in {SettlementStatus.PAYABLE, SettlementStatus.HELD}:
            raise ConflictError('Settlement cannot be paid', code='settlement_not_payable')
        row.status = SettlementStatus.PAID
        row.paid_at = datetime.now(UTC)
        if notes:
            row.notes = notes
        order = await self._repo.get_order(row.order_id)
        if order is not None and order.status == OrderStatus.DELIVERED:
            order.status = OrderStatus.COMPLETED
        await self._db.commit()
        await self._db.refresh(row)
        return self._settlement_response(row)

    async def release_due_settlements(self) -> int:
        """Move held settlements past hold_until to payable (reconcile/cron)."""
        now = datetime.now(UTC)
        rows, _ = await self._repo.list_settlements(
            seller_id=None, status=SettlementStatus.HELD, limit=200, offset=0
        )
        released = 0
        for row in rows:
            if row.hold_until and row.hold_until <= now:
                row.status = SettlementStatus.PAYABLE
                released += 1
        if released:
            await self._db.commit()
        return released

    async def list_notifications(
        self, user: CurrentUserData, *, limit: int, offset: int, unread_only: bool = False
    ) -> NotificationListResponse:
        rows, total = await self._repo.list_notifications(
            user.user_id, limit=limit, offset=offset, unread_only=unread_only
        )
        unread = await self._repo.unread_notification_count(user.user_id)
        return NotificationListResponse(
            items=[
                NotificationResponse(
                    id=r.id,
                    type=r.type,
                    title=r.title,
                    body=r.body,
                    order_id=r.order_id,
                    read_at=r.read_at,
                    created_at=r.created_at,
                )
                for r in rows
            ],
            total=total,
            unread_count=unread,
        )

    async def mark_notification_read(
        self, user: CurrentUserData, notification_id: uuid.UUID
    ) -> NotificationResponse:
        row = await self._repo.get_notification(notification_id, user.user_id)
        if row is None:
            raise NotFoundError('Notification not found', code='notification_not_found')
        row.read_at = datetime.now(UTC)
        await self._db.commit()
        return NotificationResponse(
            id=row.id,
            type=row.type,
            title=row.title,
            body=row.body,
            order_id=row.order_id,
            read_at=row.read_at,
            created_at=row.created_at,
        )

    async def refund_order(
        self, user: CurrentUserData, order_id: uuid.UUID, *, reason: str = ''
    ) -> OrderResponse:
        """Buyer/admin refund before payout — reverses stock and settlement."""
        order = await self._repo.get_order(order_id)
        if order is None:
            raise NotFoundError('Order not found', code='order_not_found')
        is_admin = user.role in {'admin', 'super_admin'}
        if order.buyer_user_id != user.user_id and not is_admin:
            raise ForbiddenError('Not your order', code='not_buyer')
        if order.status in {OrderStatus.REFUNDED, OrderStatus.CANCELLED}:
            return await self._order_response(order)
        if order.status == OrderStatus.PENDING_PAYMENT:
            order.status = OrderStatus.CANCELLED
            await self._db.commit()
            return await self._order_response(order)
        if order.status == OrderStatus.COMPLETED:
            raise ConflictError('Completed orders cannot be refunded here', code='refund_blocked')

        items = await self._repo.order_items(order.id)
        for line in items:
            line.seller_status = SellerLineStatus.REFUNDED
            if line.product_id is None:
                continue
            product = await self._repo.get_product(line.product_id)
            if product is not None:
                product.stock_qty += line.quantity
                product.stock_status = (
                    StockStatus.LIMITED if product.stock_qty <= 10 else StockStatus.IN_STOCK
                )
        order.status = OrderStatus.REFUNDED
        if order.seller_user_id is not None:
            settlement = await self._repo.get_settlement_for_order(order.id, order.seller_user_id)
            if settlement is not None and settlement.status != SettlementStatus.PAID:
                settlement.status = SettlementStatus.REVERSED
                settlement.notes = ((settlement.notes or '') + f' refund:{reason}')[:500]
        if order.checkout_id:
            checkout = await self._repo.get_checkout(order.checkout_id)
            payment = await self._repo.get_payment_by_checkout(order.checkout_id)
            siblings = await self._repo.orders_for_checkout(order.checkout_id)
            if checkout and all(o.status == OrderStatus.REFUNDED for o in siblings):
                checkout.status = CheckoutStatus.REFUNDED
                if payment:
                    payment.status = PaymentStatus.REFUNDED
        if order.seller_user_id:
            self._db.add(
                MarketplaceNotification(
                    user_id=order.seller_user_id,
                    type='marketplace_refund',
                    title='Order refunded',
                    body=f'Order was refunded. {reason}'.strip(),
                    order_id=order.id,
                )
            )
        await self._db.commit()
        log.info('marketplace_order_refunded', order_id=str(order.id), reason=reason)
        return await self._order_response(order)

    async def reconcile_pending_checkouts(self) -> dict[str, int]:
        """Expire stale pending checkouts; release due settlements."""
        now = datetime.now(UTC)
        expired = 0
        payments = await self._repo.list_stale_pending_payments(now)
        for payment in payments:
            checkout = await self._repo.get_checkout(payment.checkout_id)
            if checkout is None or checkout.status != CheckoutStatus.PENDING_PAYMENT:
                continue
            checkout.status = CheckoutStatus.CANCELLED
            payment.status = PaymentStatus.FAILED
            payment.failure_reason = 'checkout_expired'
            for order in await self._repo.orders_for_checkout(checkout.id):
                if order.status == OrderStatus.PENDING_PAYMENT:
                    order.status = OrderStatus.CANCELLED
            expired += 1
        released = await self.release_due_settlements()
        if expired:
            await self._db.commit()
        return {'expired_checkouts': expired, 'settlements_released': released}
