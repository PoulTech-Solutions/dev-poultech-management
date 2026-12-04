from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser, require_permissions, require_roles
from app.core.rate_limit import limit
from app.db.session import get_db
from app.modules.admin.dashboard_service import AdminDashboardService
from app.modules.admin.repository import AdminUsersRepository
from app.modules.admin.schemas import (
    AdminConfirmUserRequest,
    AdminCreateUserRequest,
    AdminDashboardResponse,
    AdminUserItem,
    AdminUserListResponse,
    AdminUserStatusRequest,
)
from app.modules.admin.service import AdminUsersService
from app.modules.admin.staff_tasks import (
    StaffTaskCreate,
    StaffTaskItem,
    StaffTaskListResponse,
    StaffTaskService,
    StaffTaskSummaryResponse,
    StaffTaskTypeCreate,
    StaffTaskTypeItem,
)
from app.modules.auth.repository import AuthRepository
from app.modules.mitra.repository import MitraRepository

router = APIRouter(prefix='/admin', tags=['admin'])

DbDep = Annotated[AsyncSession, Depends(get_db)]
AdminReader = Annotated[CurrentUser, Depends(require_permissions('admin:users:read'))]
AdminWriter = Annotated[CurrentUser, Depends(require_permissions('admin:users:manage'))]
AdminMitraReader = Annotated[CurrentUser, Depends(require_permissions('admin:mitra:read'))]
StaffActor = Annotated[CurrentUser, Depends(require_roles('staff', 'admin', 'super_admin'))]


async def get_admin_users_service(db: DbDep) -> AdminUsersService:
    return AdminUsersService(AdminUsersRepository(db), AuthRepository(db))


async def get_admin_dashboard_service(db: DbDep) -> AdminDashboardService:
    return AdminDashboardService(MitraRepository(db))


async def get_staff_task_service(db: DbDep) -> StaffTaskService:
    return StaffTaskService(db)


AdminS = Annotated[AdminUsersService, Depends(get_admin_users_service)]
AdminDashS = Annotated[AdminDashboardService, Depends(get_admin_dashboard_service)]
StaffTaskS = Annotated[StaffTaskService, Depends(get_staff_task_service)]


@router.get('/dashboard', dependencies=[Depends(limit('admin:read'))])
async def admin_mitra_dashboard(
    _user: AdminMitraReader,
    dash: AdminDashS,
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    sales_limit: int = Query(default=50, ge=1, le=100),
) -> AdminDashboardResponse:
    """Platform-wide Mitra farms + nested sales for admin/super_admin."""
    return await dash.dashboard(from_date=from_date, to_date=to_date, sales_limit=sales_limit)


@router.get('/staff-task-types', dependencies=[Depends(limit('admin:read'))])
async def list_staff_task_types(_user: StaffActor, tasks: StaffTaskS) -> list[StaffTaskTypeItem]:
    return await tasks.list_types()


@router.post('/staff-task-types', status_code=201, dependencies=[Depends(limit('admin:write'))])
async def create_staff_task_type(
    payload: StaffTaskTypeCreate, user: StaffActor, tasks: StaffTaskS
) -> StaffTaskTypeItem:
    return await tasks.create_type(user, payload)


@router.get('/staff-tasks/summary', dependencies=[Depends(limit('admin:read'))])
async def staff_task_summary(user: StaffActor, tasks: StaffTaskS) -> StaffTaskSummaryResponse:
    """How many tasks each person has logged. Staff only see their own count."""
    return await tasks.summary(user)


@router.get('/staff-tasks', dependencies=[Depends(limit('admin:read'))])
async def list_staff_tasks(
    user: StaffActor,
    tasks: StaffTaskS,
    limit: int = Query(30, ge=1, le=100),
    offset: int = Query(0, ge=0),
    staff_user_id: uuid.UUID | None = Query(default=None),
    kind: str | None = Query(default=None, max_length=40),
    q: str | None = Query(default=None, max_length=120),
) -> StaffTaskListResponse:
    """Staff see their own log. Admin and super admin see every staff member."""
    return await tasks.list_tasks(
        user, limit=limit, offset=offset, staff_user_id=staff_user_id, kind=kind, q=q
    )


@router.post('/staff-tasks', status_code=201, dependencies=[Depends(limit('admin:write'))])
async def create_staff_task(
    payload: StaffTaskCreate, user: StaffActor, tasks: StaffTaskS
) -> StaffTaskItem:
    return await tasks.create(user, payload)


@router.get('/users', dependencies=[Depends(limit('admin:read'))])
async def list_internal_users(
    user: AdminReader,
    admin: AdminS,
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0, le=100_000),
) -> AdminUserListResponse:
    return await admin.list_users(user, limit=limit, offset=offset)


@router.post('/users', status_code=202, dependencies=[Depends(limit('admin:write'))])
async def start_internal_user(
    payload: AdminCreateUserRequest, user: AdminWriter, admin: AdminS
) -> dict:
    """Send an OTP to the employee email. Account is created on /users/verify."""
    return await admin.start_create(user, payload)


@router.post('/users/verify', status_code=201, dependencies=[Depends(limit('admin:write'))])
async def confirm_internal_user(
    payload: AdminConfirmUserRequest, user: AdminWriter, admin: AdminS
) -> AdminUserItem:
    return await admin.confirm_create(user, payload)


@router.patch('/users/{user_id}', dependencies=[Depends(limit('admin:write'))])
async def set_internal_user_status(
    user_id: uuid.UUID, payload: AdminUserStatusRequest, user: AdminWriter, admin: AdminS
) -> AdminUserItem:
    return await admin.set_active(user, user_id, active=payload.is_active)


@router.delete('/users/{user_id}', status_code=204, dependencies=[Depends(limit('admin:write'))])
async def delete_internal_user(user_id: uuid.UUID, user: AdminWriter, admin: AdminS) -> Response:
    await admin.delete_user(user, user_id)
    return Response(status_code=204)
