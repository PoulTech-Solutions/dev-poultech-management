from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator

from app.modules.platform_billing.constants import LeadEventType, PlanInterval
from app.modules.platform_billing.limits import plan_discount_percent, plan_farm_limit

MAX_PLAN_FARMS = 100
MAX_PLAN_DISCOUNT = 90


class PlanPublicResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    name: str
    description: str | None
    price_paise: int
    interval: str
    trial_days: int
    features: dict

    @computed_field
    @property
    def farm_limit(self) -> int | None:
        return plan_farm_limit(self.features)

    @computed_field
    @property
    def discount_percent(self) -> int:
        return plan_discount_percent(self.features)

    @computed_field
    @property
    def offer_price_paise(self) -> int:
        """Price after the plan's own offer, before coupons and GST."""
        return self.price_paise - self.price_paise * self.discount_percent // 100


class PlanAdminResponse(PlanPublicResponse):
    version: int
    is_active: bool
    gateway_plan_id: str | None


class PlanCreateRequest(BaseModel):
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=2, max_length=120)
    description: str | None = None
    price_paise: int = Field(ge=0)
    interval: PlanInterval
    farm_limit: int | None = Field(default=None, ge=1, le=MAX_PLAN_FARMS)
    discount_percent: int = Field(default=0, ge=0, le=MAX_PLAN_DISCOUNT)
    trial_days: int = Field(default=0, ge=0, le=90)
    features: dict = Field(default_factory=dict)
    gateway_plan_id: str | None = None
    is_active: bool = True


class PlanUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = None
    price_paise: int | None = Field(default=None, ge=0)
    # Omit to keep; send null to remove the farm limit.
    farm_limit: int | None = Field(default=None, ge=1, le=MAX_PLAN_FARMS)
    discount_percent: int | None = Field(default=None, ge=0, le=MAX_PLAN_DISCOUNT)
    trial_days: int | None = Field(default=None, ge=0, le=90)
    features: dict | None = None
    gateway_plan_id: str | None = None
    is_active: bool | None = None


class CheckoutRequest(BaseModel):
    plan_id: uuid.UUID
    coupon_code: str | None = Field(default=None, max_length=64)
    renewal_mode: str = Field(default='manual', pattern='^(manual|auto)$')
    idempotency_key: str = Field(min_length=8, max_length=64)
    # Pay part of the plan from the Refer & Earn wallet (capped by the programme rules).
    use_wallet: bool = False

    @field_validator('coupon_code')
    @classmethod
    def _coupon(cls, v: str | None) -> str | None:
        v = (v or '').strip()
        return v or None


class CheckoutResponse(BaseModel):
    order_id: uuid.UUID
    total_paise: int
    currency: str
    razorpay_order_id: str | None
    razorpay_key_id: str | None
    mock_mode: bool
    expires_at: datetime | None
    pricing: dict


class CheckoutVerifyRequest(BaseModel):
    order_id: uuid.UUID
    razorpay_payment_id: str
    razorpay_order_id: str | None = None
    razorpay_signature: str | None = None


class SubscriptionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: str
    renewal_mode: str
    current_period_start: datetime | None
    current_period_end: datetime | None
    plan_id: uuid.UUID
    cancel_at_period_end: bool
    farm_limit: int | None = None
    farms_used: int = 0


class LeadEventRequest(BaseModel):
    event_type: LeadEventType
    plan_id: uuid.UUID | None = None


class CouponCreateRequest(BaseModel):
    code: str = Field(min_length=2, max_length=64)
    percent_off: int | None = Field(default=None, ge=1, le=100)
    amount_off_paise: int | None = Field(default=None, ge=1)
    max_redemptions: int | None = Field(default=None, ge=1)
    valid_until: datetime | None = None
    is_active: bool = True

    @field_validator('code')
    @classmethod
    def _normalize_code(cls, v: str) -> str:
        return v.strip().upper()


class UserCheckoutDiscountRequest(BaseModel):
    percent_off: int = Field(ge=1, le=100)
    valid_until: datetime | None = None
    reason: str | None = Field(default=None, max_length=500)


class RefundRequestCreate(BaseModel):
    payment_id: uuid.UUID
    amount_paise: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=2000)


class RefundApproveRequest(BaseModel):
    assigned_executor_id: uuid.UUID
    approval_note: str | None = Field(default=None, max_length=2000)


class RefundRejectRequest(BaseModel):
    rejection_reason: str = Field(min_length=3, max_length=2000)


class BillingSettingPatch(BaseModel):
    value: dict


class HumanStatusMixin(BaseModel):
    status_label: str
    detail_message: str


class PaymentListItem(HumanStatusMixin):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    order_id: uuid.UUID
    status: str
    amount_paise: int
    user_email: str | None = None
    plan_name: str | None = None
    created_at: datetime


class PaymentListResponse(BaseModel):
    items: list[PaymentListItem]
    total: int
    limit: int
    offset: int


class SubscriberListItem(BaseModel):
    user_id: uuid.UUID
    email: str | None
    plan_name: str
    status: str
    status_label: str
    detail_message: str
    subscribed_at: datetime | None
    amount_paise: int | None


class SubscriberListResponse(BaseModel):
    items: list[SubscriberListItem]
    total: int
    limit: int
    offset: int


class LeadListItem(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    email: str | None
    event_type: str
    plan_name: str | None
    detail_message: str | None
    created_at: datetime


class LeadListResponse(BaseModel):
    items: list[LeadListItem]
    total: int
    limit: int
    offset: int


class RefundRequestItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    payment_id: uuid.UUID
    amount_paise: int
    reason: str
    status: str
    assigned_executor_id: uuid.UUID | None
    approval_valid_until: datetime | None
    created_at: datetime
