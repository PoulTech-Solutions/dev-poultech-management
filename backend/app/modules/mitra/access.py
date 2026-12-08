"""Owner Farm Mitra: permissions + plan entitlement."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser, CurrentUserData
from app.core.exceptions import ForbiddenError
from app.db.models.profile import UserProfile
from app.db.session import get_db

DbDep = Annotated[AsyncSession, Depends(get_db)]

_OWNER_READ = frozenset({'mitra:read'})
_OWNER_WRITE = frozenset({'mitra:write'})
_OWNER_DELETE = frozenset({'mitra:delete'})


_OWNER_ROLES = frozenset({'user', 'farm_owner'})


def _require_codes(user: CurrentUserData, required: frozenset[str]) -> None:
    if not required.intersection(user.permission_codes):
        raise ForbiddenError('Missing permission', code='permission_required')


def _require_any_codes(user: CurrentUserData, allowed: frozenset[str]) -> None:
    if not allowed.intersection(user.permission_codes):
        raise ForbiddenError('Missing permission', code='permission_required')


async def _mitra_purchased(db: AsyncSession, user_id: uuid.UUID) -> bool:
    row = await db.execute(select(UserProfile.mitra_purchased).where(UserProfile.user_id == user_id))
    purchased = row.scalar_one_or_none()
    if purchased is None:
        return False
    return bool(purchased)


async def _owner_mitra_gate(
    user: CurrentUserData,
    db: AsyncSession,
    required: frozenset[str],
) -> CurrentUserData:
    if user.role not in _OWNER_ROLES:
        raise ForbiddenError('Farm Mitra is for poultry owners only', code='mitra_owner_only')
    _require_codes(user, required)
    if not await _mitra_purchased(db, user.user_id):
        raise ForbiddenError('Farm Mitra requires an active plan', code='mitra_not_purchased')
    return user


async def mitra_reader(user: CurrentUser, db: DbDep) -> CurrentUserData:
    return await _owner_mitra_gate(user, db, _OWNER_READ)


async def mitra_writer(user: CurrentUser, db: DbDep) -> CurrentUserData:
    return await _owner_mitra_gate(user, db, _OWNER_WRITE)


async def mitra_deleter(user: CurrentUser, db: DbDep) -> CurrentUserData:
    if user.role not in _OWNER_ROLES:
        raise ForbiddenError('Farm Mitra is for poultry owners only', code='mitra_owner_only')
    _require_any_codes(user, _OWNER_WRITE | _OWNER_DELETE)
    if not await _mitra_purchased(db, user.user_id):
        raise ForbiddenError('Farm Mitra requires an active plan', code='mitra_not_purchased')
    return user


MitraReader = Annotated[CurrentUserData, Depends(mitra_reader)]
MitraWriter = Annotated[CurrentUserData, Depends(mitra_writer)]
MitraDeleter = Annotated[CurrentUserData, Depends(mitra_deleter)]
