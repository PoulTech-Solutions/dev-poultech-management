from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from app.core.config import Settings, get_settings
from app.core.deps import CurrentUser, require_permissions
from app.core.rate_limit import limit
from app.db.session import DbSession
from app.modules.platform_billing.repository import PlatformBillingRepository
from app.modules.platform_billing.schemas import (
    BillingSettingPatch,
    CheckoutRequest,
    CheckoutVerifyRequest,
    CouponCreateRequest,
    LeadEventRequest,
    PlanCreateRequest,
    PlanUpdateRequest,
    RefundApproveRequest,
    RefundRejectRequest,
    RefundRequestCreate,
    UserCheckoutDiscountRequest,
)
from app.modules.platform_billing.service import PlatformBillingService

router = APIRouter(prefix='/billing', tags=['billing'])

CheckoutUser = Annotated[CurrentUser, Depends(require_permissions('billing:checkout'))]
PlansManager = Annotated[CurrentUser, Depends(require_permissions('billing:plans:manage'))]
CouponsManager = Annotated[CurrentUser, Depends(require_permissions('billing:coupons:manage'))]
DiscountManager = Annotated[CurrentUser, Depends(require_permissions('billing:discount:assign'))]
SettingsManager = Annotated[CurrentUser, Depends(require_permissions('billing:settings:manage'))]
SubscribersReader = Annotated[CurrentUser, Depends(require_permissions('billing:subscribers:read'))]
LeadsReader = Annotated[CurrentUser, Depends(require_permissions('billing:leads:read'))]
PaymentsReader = Annotated[CurrentUser, Depends(require_permissions('billing:subscribers:read'))]
RefundRequester = Annotated[CurrentUser, Depends(require_permissions('billing:refund:request'))]
RefundApprover = Annotated[CurrentUser, Depends(require_permissions('billing:refund:approve'))]


def get_billing_service(
    db: DbSession, settings: Annotated[Settings, Depends(get_settings)]
) -> PlatformBillingService:
    return PlatformBillingService(PlatformBillingRepository(db), settings)


BillingS = Annotated[PlatformBillingService, Depends(get_billing_service)]


@router.get('/plans', dependencies=[Depends(limit('billing:read'))])
async def list_plans(_user: CurrentUser, billing: BillingS) -> list:
    return await billing.list_public_plans()


@router.post('/checkout', dependencies=[Depends(limit('billing:write'))])
async def checkout(payload: CheckoutRequest, user: CheckoutUser, billing: BillingS):
    return await billing.start_checkout(user, payload)


@router.post('/checkout/verify', dependencies=[Depends(limit('billing:write'))])
async def verify_checkout(payload: CheckoutVerifyRequest, user: CheckoutUser, billing: BillingS):
    return await billing.verify_checkout(user, payload)


@router.get('/subscription', dependencies=[Depends(limit('billing:read'))])
async def my_subscription(user: CheckoutUser, billing: BillingS):
    return await billing.get_subscription(user)


@router.post('/leads/event', status_code=204, dependencies=[Depends(limit('billing:write'))])
async def lead_event(payload: LeadEventRequest, user: CheckoutUser, billing: BillingS) -> Response:
    await billing.record_lead(user, payload.event_type, payload.plan_id)
    return Response(status_code=204)


@router.get('/admin/plans', dependencies=[Depends(limit('billing:admin'))])
async def admin_list_plans(
    _user: PlansManager,
    billing: BillingS,
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0),
) -> list:
    return await billing.list_admin_plans(limit=limit, offset=offset)


@router.post('/admin/plans', status_code=201, dependencies=[Depends(limit('billing:admin'))])
async def admin_create_plan(user: PlansManager, billing: BillingS, payload: PlanCreateRequest):
    return await billing.create_plan(user, payload)


@router.patch('/admin/plans/{plan_id}', dependencies=[Depends(limit('billing:admin'))])
async def admin_update_plan(
    plan_id: uuid.UUID, user: PlansManager, billing: BillingS, payload: PlanUpdateRequest
):
    return await billing.update_plan(user, plan_id, payload)


@router.get('/admin/subscribers', dependencies=[Depends(limit('billing:admin'))])
async def admin_subscribers(
    _user: SubscribersReader,
    billing: BillingS,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    return await billing.list_subscribers(limit=limit, offset=offset)


@router.get('/admin/leads', dependencies=[Depends(limit('billing:admin'))])
async def admin_leads(
    _user: LeadsReader,
    billing: BillingS,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    return await billing.list_leads(limit=limit, offset=offset)


@router.get('/admin/payments', dependencies=[Depends(limit('billing:admin'))])
async def admin_payments(
    _user: PaymentsReader,
    billing: BillingS,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    return await billing.list_payments_admin(limit=limit, offset=offset)


@router.post('/admin/coupons', status_code=201, dependencies=[Depends(limit('billing:admin'))])
async def admin_create_coupon(user: CouponsManager, billing: BillingS, payload: CouponCreateRequest):
    return await billing.create_coupon(user, payload)


@router.post(
    '/admin/users/{user_id}/checkout-discount',
    status_code=201,
    dependencies=[Depends(limit('billing:admin'))],
)
async def admin_assign_discount(
    user_id: uuid.UUID,
    actor: DiscountManager,
    billing: BillingS,
    payload: UserCheckoutDiscountRequest,
):
    return await billing.assign_checkout_discount(actor, user_id, payload)


@router.post('/admin/refund-requests', status_code=201, dependencies=[Depends(limit('billing:admin'))])
async def create_refund_request(user: RefundRequester, billing: BillingS, payload: RefundRequestCreate):
    return await billing.request_refund(user, payload)


@router.get('/admin/refund-requests', dependencies=[Depends(limit('billing:admin'))])
async def list_refund_requests(
    _user: RefundRequester,
    billing: BillingS,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    return await billing.list_refund_requests(limit=limit, offset=offset)


@router.post('/admin/refund-requests/{request_id}/approve', dependencies=[Depends(limit('billing:admin'))])
async def approve_refund(
    request_id: uuid.UUID,
    user: RefundApprover,
    billing: BillingS,
    payload: RefundApproveRequest,
):
    return await billing.approve_refund(user, request_id, payload)


@router.post('/admin/refund-requests/{request_id}/reject', dependencies=[Depends(limit('billing:admin'))])
async def reject_refund(
    request_id: uuid.UUID,
    user: RefundApprover,
    billing: BillingS,
    payload: RefundRejectRequest,
):
    return await billing.reject_refund(user, request_id, payload)


@router.post('/admin/refund-requests/{request_id}/execute', dependencies=[Depends(limit('billing:admin'))])
async def execute_refund(request_id: uuid.UUID, user: RefundRequester, billing: BillingS):
    return await billing.execute_refund(user, request_id)


@router.get('/admin/settings/{key}', dependencies=[Depends(limit('billing:admin'))])
async def read_setting(_user: SettingsManager, billing: BillingS, key: str) -> dict:
    value = await billing.get_setting(key)
    return {'key': key, 'value': value or {}}


@router.patch('/admin/settings/{key}', dependencies=[Depends(limit('billing:admin'))])
async def patch_setting(
    key: str, user: SettingsManager, billing: BillingS, payload: BillingSettingPatch
) -> dict:
    value = await billing.upsert_setting(user, key, payload.value)
    return {'key': key, 'value': value}
