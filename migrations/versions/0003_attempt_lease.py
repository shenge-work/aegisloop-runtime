"""Add attempt timestamps and per-task fencing token uniqueness.

Revision ID: 0003_attempt_lease
Revises: 0002_client_request_id
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_attempt_lease"
down_revision: str | None = "0002_client_request_id"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "task_attempts",
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    # Fencing tokens must strictly increase per task; the unique key blocks duplicates.
    op.create_unique_constraint(
        "uq_attempts_task_token",
        "task_attempts",
        ["task_id", "fencing_token"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_attempts_task_token", "task_attempts", type_="unique")
    op.drop_column("task_attempts", "created_at")
