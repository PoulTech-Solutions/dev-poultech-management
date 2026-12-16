from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ProductResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    category: str
    description: str
    price: float
    unit: str
    rating: str
    stock: str
    stock_qty: int
    picture: str
    image_url: str | None = None
    dealer_name: str
    dealer_phone: str
    status: str
    seller_user_id: uuid.UUID | None = None


class ProductListResponse(BaseModel):
    items: list[ProductResponse]
    total: int
    limit: int
    offset: int


class CategoryListResponse(BaseModel):
    items: list[str]


class SellerProductCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    category: Literal['Chicks', 'Feed', 'Equipment']
    description: str = Field(default='', max_length=4000)
    price: float = Field(gt=0, le=1_000_000)
    unit: str = Field(min_length=1, max_length=64)
    picture: str = Field(default='sack', max_length=64)
    image_url: str | None = Field(default=None, max_length=500)
    stock_qty: int = Field(default=0, ge=0)
    dealer_name: str = Field(min_length=1, max_length=200)
    dealer_phone: str = Field(min_length=10, max_length=16)
    status: Literal['draft', 'active', 'paused'] = 'active'


class SellerProductUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    category: Literal['Chicks', 'Feed', 'Equipment'] | None = None
    description: str | None = Field(default=None, max_length=4000)
    price: float | None = Field(default=None, gt=0, le=1_000_000)
    unit: str | None = Field(default=None, min_length=1, max_length=64)
    picture: str | None = Field(default=None, max_length=64)
    image_url: str | None = Field(default=None, max_length=500)
    stock_qty: int | None = Field(default=None, ge=0)
    dealer_name: str | None = Field(default=None, min_length=1, max_length=200)
    dealer_phone: str | None = Field(default=None, min_length=10, max_length=16)
    status: Literal['draft', 'active', 'paused'] | None = None


class CartLineResponse(BaseModel):
    product_id: uuid.UUID
    name: str
    category: str
    unit: str
    price: float
    picture: str
    dealer_name: str
    quantity: int
    line_total: float


class CartResponse(BaseModel):
    items: list[CartLineResponse]
    item_count: int
    subtotal: float
    tax: float
    total: float
    gst_percent: float


class CartUpsertRequest(BaseModel):
    product_id: uuid.UUID
    quantity: int = Field(default=1, ge=1, le=999)


class CartSetQtyRequest(BaseModel):
    quantity: int = Field(ge=0, le=999)


class CheckoutRequest(BaseModel):
    phone: str = Field(min_length=10, max_length=16)
    delivery_note: str = Field(default='', max_length=2000)
    idempotency_key: str = Field(min_length=16, max_length=64)


class CheckoutResponse(BaseModel):
    order_id: uuid.UUID
    checkout_id: uuid.UUID | None = None
    order_ids: list[uuid.UUID] = Field(default_factory=list)
    payment_status: str = 'pending'
    total_paise: int
    currency: str
    razorpay_order_id: str
    razorpay_key_id: str
    mock_mode: bool
    expires_at: datetime | None
    subtotal: float
    tax: float
    total: float


class CheckoutVerifyRequest(BaseModel):
    order_id: uuid.UUID
    razorpay_payment_id: str = Field(min_length=4, max_length=120)
    razorpay_order_id: str | None = None
    razorpay_signature: str | None = None
    payment_method: Literal['upi', 'card', 'netbanking', 'cod'] = 'upi'


class OrderItemResponse(BaseModel):
    product_id: uuid.UUID | None
    name: str
    category: str
    unit: str
    price: float
    picture: str
    dealer_name: str
    quantity: int
    line_total: float
    seller_user_id: uuid.UUID | None = None
    seller_status: str


class OrderResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    created_at: datetime
    status: str
    delivery_note: str
    phone: str
    items: list[OrderItemResponse]
    item_count: int
    subtotal: float
    tax: float
    total: float
    payment_id: str | None = None
    payment_method: str | None = None
    checkout_id: uuid.UUID | None = None
    seller_user_id: uuid.UUID | None = None
    payment_status: str | None = None


class OrderListResponse(BaseModel):
    items: list[OrderResponse]
    total: int


class SellerOrderStatusRequest(BaseModel):
    status: Literal['accepted', 'confirmed', 'shipped', 'delivered']


class SettlementResponse(BaseModel):
    id: uuid.UUID
    order_id: uuid.UUID
    seller_user_id: uuid.UUID
    gross: float
    fee: float
    net: float
    status: str
    hold_until: datetime | None = None
    paid_at: datetime | None = None
    notes: str | None = None


class SettlementListResponse(BaseModel):
    items: list[SettlementResponse]
    total: int


class SettlementMarkPaidRequest(BaseModel):
    notes: str | None = Field(default=None, max_length=500)


class NotificationResponse(BaseModel):
    id: uuid.UUID
    type: str
    title: str
    body: str
    order_id: uuid.UUID | None = None
    read_at: datetime | None = None
    created_at: datetime


class NotificationListResponse(BaseModel):
    items: list[NotificationResponse]
    total: int
    unread_count: int


class RefundRequest(BaseModel):
    reason: str = Field(default='', max_length=500)
