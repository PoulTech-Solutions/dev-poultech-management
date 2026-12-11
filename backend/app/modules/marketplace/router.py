from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.deps import CurrentUserData, require_permissions
from app.core.rate_limit import limit
from app.db.session import get_db
from app.modules.marketplace.schemas import (
    CartResponse,
    CartSetQtyRequest,
    CartUpsertRequest,
    CategoryListResponse,
    CheckoutRequest,
    CheckoutResponse,
    CheckoutVerifyRequest,
    NotificationListResponse,
    NotificationResponse,
    OrderListResponse,
    OrderResponse,
    ProductListResponse,
    ProductResponse,
    RefundRequest,
    SellerOrderStatusRequest,
    SellerProductCreateRequest,
    SellerProductUpdateRequest,
    SettlementListResponse,
    SettlementMarkPaidRequest,
    SettlementResponse,
)
from app.modules.marketplace.service import MarketplaceService

router = APIRouter(prefix='/marketplace', tags=['marketplace'])

DbDep = Annotated[AsyncSession, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


async def get_marketplace_service(db: DbDep, settings: SettingsDep) -> MarketplaceService:
    return MarketplaceService(db, settings)


MarketS = Annotated[MarketplaceService, Depends(get_marketplace_service)]
Reader = Annotated[CurrentUserData, Depends(require_permissions('marketplace:read'))]
Writer = Annotated[CurrentUserData, Depends(require_permissions('marketplace:write'))]
Moderator = Annotated[CurrentUserData, Depends(require_permissions('marketplace:moderate'))]


@router.get('/categories', dependencies=[Depends(limit('marketplace:read'))])
async def list_categories(_user: Reader, market: MarketS) -> CategoryListResponse:
    return CategoryListResponse(items=await market.list_categories())


@router.get('/products', dependencies=[Depends(limit('marketplace:read'))])
async def list_products(
    _user: Reader,
    market: MarketS,
    q: str | None = None,
    category: str | None = None,
    seller_id: uuid.UUID | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> ProductListResponse:
    return await market.list_catalogue(
        q=q, category=category, seller_id=seller_id, limit=limit, offset=offset
    )


@router.get('/products/{product_id}', dependencies=[Depends(limit('marketplace:read'))])
async def get_product(
    product_id: uuid.UUID, _user: Reader, market: MarketS
) -> ProductResponse:
    return await market.get_product(product_id)


@router.get('/cart', dependencies=[Depends(limit('marketplace:read'))])
async def get_cart(user: Reader, market: MarketS) -> CartResponse:
    return await market.get_cart(user)


@router.put('/cart/items', dependencies=[Depends(limit('marketplace:read'))])
async def upsert_cart_item(
    payload: CartUpsertRequest, user: Reader, market: MarketS
) -> CartResponse:
    return await market.upsert_cart_item(user, payload)


@router.patch('/cart/items/{product_id}', dependencies=[Depends(limit('marketplace:read'))])
async def set_cart_item_qty(
    product_id: uuid.UUID,
    payload: CartSetQtyRequest,
    user: Reader,
    market: MarketS,
) -> CartResponse:
    return await market.set_cart_qty(user, product_id, payload)


@router.delete('/cart/items/{product_id}', dependencies=[Depends(limit('marketplace:read'))])
async def remove_cart_item(
    product_id: uuid.UUID, user: Reader, market: MarketS
) -> CartResponse:
    return await market.remove_cart_item(user, product_id)


@router.delete('/cart', dependencies=[Depends(limit('marketplace:read'))])
async def clear_cart(user: Reader, market: MarketS) -> CartResponse:
    return await market.clear_cart(user)


@router.post('/checkout', dependencies=[Depends(limit('marketplace:read'))])
async def checkout(
    payload: CheckoutRequest, user: Reader, market: MarketS
) -> CheckoutResponse:
    return await market.checkout(user, payload)


@router.post('/checkout/verify', dependencies=[Depends(limit('marketplace:read'))])
async def verify_checkout(
    payload: CheckoutVerifyRequest, user: Reader, market: MarketS
) -> OrderResponse:
    return await market.verify_checkout(user, payload)


@router.get('/orders', dependencies=[Depends(limit('marketplace:read'))])
async def list_orders(
    user: Reader,
    market: MarketS,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> OrderListResponse:
    return await market.list_buyer_orders(user, limit=limit, offset=offset)


@router.get('/orders/{order_id}', dependencies=[Depends(limit('marketplace:read'))])
async def get_order(
    order_id: uuid.UUID, user: Reader, market: MarketS
) -> OrderResponse:
    return await market.get_buyer_order(user, order_id)


@router.post('/orders/{order_id}/refund', dependencies=[Depends(limit('marketplace:read'))])
async def refund_order(
    order_id: uuid.UUID,
    payload: RefundRequest,
    user: Reader,
    market: MarketS,
) -> OrderResponse:
    return await market.refund_order(user, order_id, reason=payload.reason)


@router.get('/notifications', dependencies=[Depends(limit('marketplace:read'))])
async def list_notifications(
    user: Reader,
    market: MarketS,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    unread_only: bool = False,
) -> NotificationListResponse:
    return await market.list_notifications(
        user, limit=limit, offset=offset, unread_only=unread_only
    )


@router.post('/notifications/{notification_id}/read', dependencies=[Depends(limit('marketplace:read'))])
async def mark_notification_read(
    notification_id: uuid.UUID, user: Reader, market: MarketS
) -> NotificationResponse:
    return await market.mark_notification_read(user, notification_id)


@router.get('/seller/products', dependencies=[Depends(limit('marketplace:write'))])
async def seller_products(
    user: Writer,
    market: MarketS,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> ProductListResponse:
    return await market.list_seller_products(user, limit=limit, offset=offset)


@router.post('/seller/products', dependencies=[Depends(limit('marketplace:write'))])
async def create_seller_product(
    payload: SellerProductCreateRequest, user: Writer, market: MarketS
) -> ProductResponse:
    return await market.create_seller_product(user, payload)


@router.patch('/seller/products/{product_id}', dependencies=[Depends(limit('marketplace:write'))])
async def update_seller_product(
    product_id: uuid.UUID,
    payload: SellerProductUpdateRequest,
    user: Writer,
    market: MarketS,
) -> ProductResponse:
    return await market.update_seller_product(user, product_id, payload)


@router.delete('/seller/products/{product_id}', dependencies=[Depends(limit('marketplace:write'))])
async def delete_seller_product(
    product_id: uuid.UUID, user: Writer, market: MarketS
) -> dict[str, str]:
    await market.delete_seller_product(user, product_id)
    return {'message': 'Product removed'}


@router.get('/seller/orders', dependencies=[Depends(limit('marketplace:write'))])
async def seller_orders(
    user: Writer,
    market: MarketS,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> OrderListResponse:
    return await market.list_seller_orders(user, limit=limit, offset=offset)


@router.patch('/seller/orders/{order_id}/status', dependencies=[Depends(limit('marketplace:write'))])
async def seller_order_status(
    order_id: uuid.UUID,
    payload: SellerOrderStatusRequest,
    user: Writer,
    market: MarketS,
) -> OrderResponse:
    return await market.update_seller_order_status(user, order_id, payload.status)


@router.get('/seller/settlements', dependencies=[Depends(limit('marketplace:write'))])
async def seller_settlements(
    user: Writer,
    market: MarketS,
    status: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> SettlementListResponse:
    return await market.list_seller_settlements(
        user, status=status, limit=limit, offset=offset
    )


@router.get('/admin/products', dependencies=[Depends(limit('marketplace:admin'))])
async def admin_products(
    _user: Moderator,
    market: MarketS,
    status: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> ProductListResponse:
    return await market.admin_list_products(status=status, limit=limit, offset=offset)


@router.post('/admin/products/{product_id}/approve', dependencies=[Depends(limit('marketplace:admin'))])
async def admin_approve(
    product_id: uuid.UUID, _user: Moderator, market: MarketS
) -> ProductResponse:
    return await market.admin_set_status(product_id, 'active')


@router.post('/admin/products/{product_id}/reject', dependencies=[Depends(limit('marketplace:admin'))])
async def admin_reject(
    product_id: uuid.UUID, _user: Moderator, market: MarketS
) -> ProductResponse:
    return await market.admin_set_status(product_id, 'rejected')


@router.get('/admin/settlements', dependencies=[Depends(limit('marketplace:admin'))])
async def admin_settlements(
    _user: Moderator,
    market: MarketS,
    status: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> SettlementListResponse:
    return await market.list_admin_settlements(status=status, limit=limit, offset=offset)


@router.post(
    '/admin/settlements/{settlement_id}/mark-paid',
    dependencies=[Depends(limit('marketplace:admin'))],
)
async def admin_mark_settlement_paid(
    settlement_id: uuid.UUID,
    payload: SettlementMarkPaidRequest,
    _user: Moderator,
    market: MarketS,
) -> SettlementResponse:
    return await market.mark_settlement_paid(settlement_id, notes=payload.notes)


@router.post('/admin/reconcile', dependencies=[Depends(limit('marketplace:admin'))])
async def admin_reconcile(_user: Moderator, market: MarketS) -> dict[str, int]:
    return await market.reconcile_pending_checkouts()
