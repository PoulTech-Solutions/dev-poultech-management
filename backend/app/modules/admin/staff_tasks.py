from __future__ import annotations

import re
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUserData
from app.core.exceptions import AppError, ConflictError, ForbiddenError
from app.db.models.profile import UserProfile
from app.db.models.staff_task import BUILTIN_TASK_TYPES, STAFF_TASK_KINDS, StaffTask
from app.db.models.staff_task_type import StaffTaskType
from app.db.models.users import User


class StaffTaskCreate(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)

    kind: str = Field(min_length=1, max_length=40, pattern=r'^[a-z0-9_]+$')
    note: str = Field(min_length=3, max_length=500)
    subject: str | None = Field(default=None, max_length=160)


class StaffTaskItem(BaseModel):
    model_config = ConfigDict(extra='forbid')

    id: uuid.UUID
    kind: str
    note: str
    subject: str | None
    created_at: datetime
    staff_user_id: uuid.UUID
    staff_name: str
    staff_email: str


class StaffTaskListResponse(BaseModel):
    model_config = ConfigDict(extra='forbid')

    items: list[StaffTaskItem]
    total: int
    limit: int
    offset: int


class StaffTaskKindCount(BaseModel):
    model_config = ConfigDict(extra='forbid')

    kind: str
    count: int


class StaffTaskPersonSummary(BaseModel):
    model_config = ConfigDict(extra='forbid')

    staff_user_id: uuid.UUID
    staff_name: str
    staff_email: str
    total: int
    by_kind: list[StaffTaskKindCount]


class StaffTaskSummaryResponse(BaseModel):
    model_config = ConfigDict(extra='forbid')

    people: list[StaffTaskPersonSummary]
    total: int


class StaffTaskTypeItem(BaseModel):
    model_config = ConfigDict(extra='forbid')

    slug: str
    label: str
    is_builtin: bool


class StaffTaskTypeCreate(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)

    label: str = Field(min_length=2, max_length=80)


def _contains(value: str) -> str:
    escaped = value.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
    return f'%{escaped}%'


def _sees_all(user: CurrentUserData) -> bool:
    return user.has_role('admin', 'super_admin')


def _slug(label: str) -> str:
    slug = re.sub(r'[^a-z0-9]+', '_', label.lower()).strip('_')[:40].strip('_')
    return slug or 'task'


class StaffTaskService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(self, actor: CurrentUserData, payload: StaffTaskCreate) -> StaffTaskItem:
        if not actor.has_role('staff'):
            raise ForbiddenError('Only staff can log tasks', code='role_forbidden')
        known = await self.db.scalar(select(StaffTaskType.id).where(StaffTaskType.slug == payload.kind))
        if known is None and payload.kind not in STAFF_TASK_KINDS:
            raise AppError('Unknown task type', code='bad_request')
        row = StaffTask(
            staff_user_id=actor.user_id,
            kind=payload.kind,
            note=payload.note.strip(),
            subject=(payload.subject or '').strip() or None,
        )
        self.db.add(row)
        await self.db.commit()
        await self.db.refresh(row)
        name, email = await self._staff_label(actor.user_id)
        return _to_item(row, name=name, email=email)

    async def list_tasks(
        self,
        actor: CurrentUserData,
        *,
        limit: int,
        offset: int,
        staff_user_id: uuid.UUID | None = None,
        kind: str | None = None,
        q: str | None = None,
    ) -> StaffTaskListResponse:
        filters = []
        if not _sees_all(actor):
            filters.append(StaffTask.staff_user_id == actor.user_id)
        elif staff_user_id is not None:
            filters.append(StaffTask.staff_user_id == staff_user_id)
        if kind:
            if kind not in STAFF_TASK_KINDS:
                raise AppError('Unknown task type', code='bad_request')
            filters.append(StaffTask.kind == kind)
        needle = (q or '').strip()
        if needle:
            pattern = _contains(needle)
            filters.append(
                or_(
                    StaffTask.note.ilike(pattern, escape='\\'),
                    StaffTask.subject.ilike(pattern, escape='\\'),
                    User.email.ilike(pattern, escape='\\'),
                    UserProfile.first_name.ilike(pattern, escape='\\'),
                    UserProfile.last_name.ilike(pattern, escape='\\'),
                )
            )

        count_stmt = (
            select(func.count(StaffTask.id))
            .select_from(StaffTask)
            .join(User, User.id == StaffTask.staff_user_id)
            .outerjoin(UserProfile, UserProfile.user_id == User.id)
        )
        list_stmt = (
            select(StaffTask, User.email, UserProfile.first_name, UserProfile.last_name)
            .join(User, User.id == StaffTask.staff_user_id)
            .outerjoin(UserProfile, UserProfile.user_id == User.id)
            .order_by(StaffTask.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        if filters:
            count_stmt = count_stmt.where(*filters)
            list_stmt = list_stmt.where(*filters)
        total = int((await self.db.execute(count_stmt)).scalar_one())
        rows = (await self.db.execute(list_stmt)).all()
        items = [
            _to_item(
                task,
                name=' '.join(part for part in (first or '', last or '') if part).strip() or email,
                email=email,
            )
            for task, email, first, last in rows
        ]
        return StaffTaskListResponse(items=items, total=total, limit=limit, offset=offset)

    async def summary(self, actor: CurrentUserData) -> StaffTaskSummaryResponse:
        filters = []
        if not _sees_all(actor):
            filters.append(StaffTask.staff_user_id == actor.user_id)
        stmt = (
            select(
                StaffTask.staff_user_id,
                StaffTask.kind,
                func.count(),
                User.email,
                UserProfile.first_name,
                UserProfile.last_name,
            )
            .join(User, User.id == StaffTask.staff_user_id)
            .outerjoin(UserProfile, UserProfile.user_id == User.id)
            .group_by(
                StaffTask.staff_user_id,
                StaffTask.kind,
                User.email,
                UserProfile.first_name,
                UserProfile.last_name,
            )
        )
        if filters:
            stmt = stmt.where(*filters)
        rows = (await self.db.execute(stmt)).all()
        people: dict[uuid.UUID, StaffTaskPersonSummary] = {}
        for staff_id, kind, count, email, first, last in rows:
            person = people.get(staff_id)
            if person is None:
                name = ' '.join(part for part in (first or '', last or '') if part).strip() or email
                person = StaffTaskPersonSummary(
                    staff_user_id=staff_id,
                    staff_name=name,
                    staff_email=email,
                    total=0,
                    by_kind=[],
                )
                people[staff_id] = person
            amount = int(count)
            person.total += amount
            person.by_kind.append(StaffTaskKindCount(kind=kind, count=amount))
        ordered = sorted(people.values(), key=lambda person: (-person.total, person.staff_name.lower()))
        for person in ordered:
            person.by_kind.sort(key=lambda item: -item.count)
        return StaffTaskSummaryResponse(people=ordered, total=sum(person.total for person in ordered))

    async def list_types(self) -> list[StaffTaskTypeItem]:
        rows = (
            await self.db.execute(
                select(StaffTaskType).order_by(StaffTaskType.sort_order, StaffTaskType.label)
            )
        ).scalars().all()
        if not rows:
            return [
                StaffTaskTypeItem(slug=slug, label=label, is_builtin=True)
                for slug, label, _order in BUILTIN_TASK_TYPES
            ]
        return [StaffTaskTypeItem(slug=row.slug, label=row.label, is_builtin=row.is_builtin) for row in rows]

    async def create_type(self, actor: CurrentUserData, payload: StaffTaskTypeCreate) -> StaffTaskTypeItem:
        if not _sees_all(actor):
            raise ForbiddenError('Only an admin can add a task type', code='role_forbidden')
        label = payload.label.strip()
        taken = await self.db.scalar(
            select(StaffTaskType.id).where(func.lower(StaffTaskType.label) == label.lower())
        )
        if taken is not None:
            raise ConflictError('That task type already exists')
        slug = _slug(label)
        base = slug
        suffix_n = 2
        while await self.db.scalar(select(StaffTaskType.id).where(StaffTaskType.slug == slug)):
            suffix = f'_{suffix_n}'
            slug = f'{base[: 40 - len(suffix)]}{suffix}'
            suffix_n += 1
        row = StaffTaskType(slug=slug, label=label, sort_order=100, is_builtin=False)
        self.db.add(row)
        await self.db.commit()
        await self.db.refresh(row)
        return StaffTaskTypeItem(slug=row.slug, label=row.label, is_builtin=False)

    async def _staff_label(self, user_id: uuid.UUID) -> tuple[str, str]:
        row = (
            await self.db.execute(
                select(User.email, UserProfile.first_name, UserProfile.last_name)
                .outerjoin(UserProfile, UserProfile.user_id == User.id)
                .where(User.id == user_id)
            )
        ).one()
        email, first, last = row
        name = ' '.join(part for part in (first or '', last or '') if part).strip() or email
        return name, email


def _to_item(task: StaffTask, *, name: str, email: str) -> StaffTaskItem:
    return StaffTaskItem(
        id=task.id,
        kind=task.kind,
        note=task.note,
        subject=task.subject,
        created_at=task.created_at,
        staff_user_id=task.staff_user_id,
        staff_name=name,
        staff_email=email,
    )
