import uuid

from sqlalchemy import ForeignKey, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import TimestampMixin, UUIDPrimaryKeyMixin

STAFF_TASK_KINDS = (
    'call_user',
    'raw_material_rate',
    'egg_rate',
    'broiler_rate',
    'cull_rate',
    'other',
)

BUILTIN_TASK_TYPES: tuple[tuple[str, str, int], ...] = (
    ('call_user', 'Called a user', 1),
    ('raw_material_rate', 'Raw material rate', 2),
    ('egg_rate', 'Egg rate', 3),
    ('broiler_rate', 'Broiler rate', 4),
    ('cull_rate', 'Cull rate', 5),
    ('other', 'Other', 6),
)


class StaffTask(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Work a staff member logged, so admin can review the whole team."""

    __tablename__ = 'staff_tasks'

    staff_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    note: Mapped[str] = mapped_column(String(500), nullable=False)
    subject: Mapped[str | None] = mapped_column(String(160))
