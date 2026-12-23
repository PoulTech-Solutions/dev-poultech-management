"""Append-only audit entries for Mitra billing and unit lifecycle."""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.audit import AuditLog


async def write_mitra_audit(
    db: AsyncSession,
    actor_id: uuid.UUID | None,
    action: str,
    *,
    target_type: str,
    target_id: str,
    details: dict | None = None,
) -> None:
    db.add(
        AuditLog(
            actor_id=actor_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            details=details or {},
        )
    )
