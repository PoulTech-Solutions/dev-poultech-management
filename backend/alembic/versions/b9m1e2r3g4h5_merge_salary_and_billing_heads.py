"""merge salary and billing migration heads

Revision ID: b9m1e2r3g4h5
Revises: z6r1t3u05p46, a8t4u5v16q47
"""

from __future__ import annotations

from collections.abc import Sequence

revision: str = 'b9m1e2r3g4h5'
down_revision: str | Sequence[str] | None = ('z6r1t3u05p46', 'a8t4u5v16q47')
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
