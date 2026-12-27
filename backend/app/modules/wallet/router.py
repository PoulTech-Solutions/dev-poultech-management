from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.core.deps import CurrentUser, require_permissions
from app.core.rate_limit import limit
from app.db.session import DbSession
from app.modules.wallet.schemas import (
    AdminWalletAdjustRequest,
    AdminWalletView,
    ApplyReferralRequest,
    ReferralSettings,
    ReferralSummary,
    WalletEntryList,
    WalletSummary,
)
from app.modules.wallet.service import WalletService

router = APIRouter(prefix='/wallet', tags=['wallet'])

# Reuse billing permissions so no new role seeding is needed.
SettingsManager = Annotated[CurrentUser, Depends(require_permissions('billing:settings:manage'))]
WalletAdjuster = Annotated[CurrentUser, Depends(require_permissions('billing:discount:assign'))]
WalletReader = Annotated[CurrentUser, Depends(require_permissions('billing:subscribers:read'))]


def get_wallet_service(db: DbSession) -> WalletService:
    return WalletService(db)


WalletS = Annotated[WalletService, Depends(get_wallet_service)]


@router.get('', response_model=WalletSummary, dependencies=[Depends(limit('wallet:read'))])
async def my_wallet(user: CurrentUser, wallet: WalletS) -> WalletSummary:
    return await wallet.summary(user)


@router.get('/entries', response_model=WalletEntryList, dependencies=[Depends(limit('wallet:read'))])
async def my_entries(
    user: CurrentUser,
    wallet: WalletS,
    limit_: Annotated[int, Query(alias='limit', ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> WalletEntryList:
    return await wallet.list_entries(user, limit=limit_, offset=offset)


@router.post('/referral/apply', response_model=ReferralSummary, dependencies=[Depends(limit('wallet:apply'))])
async def apply_referral(
    payload: ApplyReferralRequest, user: CurrentUser, wallet: WalletS
) -> ReferralSummary:
    return await wallet.apply_code(user, payload)


@router.get(
    '/admin/settings', response_model=ReferralSettings, dependencies=[Depends(limit('billing:admin'))]
)
async def get_program(_user: SettingsManager, wallet: WalletS) -> ReferralSettings:
    return await wallet.settings()


@router.put(
    '/admin/settings', response_model=ReferralSettings, dependencies=[Depends(limit('billing:admin'))]
)
async def put_program(payload: ReferralSettings, user: SettingsManager, wallet: WalletS) -> ReferralSettings:
    return await wallet.save_settings(user, payload)


@router.get(
    '/admin/users/{user_id}', response_model=AdminWalletView, dependencies=[Depends(limit('billing:admin'))]
)
async def admin_view(user_id: uuid.UUID, _user: WalletReader, wallet: WalletS) -> AdminWalletView:
    return await wallet.admin_view(user_id)


@router.post(
    '/admin/users/{user_id}/adjust',
    response_model=AdminWalletView,
    dependencies=[Depends(limit('billing:admin'))],
)
async def admin_adjust(
    user_id: uuid.UUID, payload: AdminWalletAdjustRequest, user: WalletAdjuster, wallet: WalletS
) -> AdminWalletView:
    return await wallet.admin_adjust(user, user_id, payload)
