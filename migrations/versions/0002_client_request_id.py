"""Add client_request_id for idempotent task creation.

Revision ID: 0002_client_request_id
Revises: 0001_initial
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_client_request_id"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("client_request_id", sa.String(200), nullable=True))
    # NULL never collides in PostgreSQL, so legacy rows stay valid.
    op.create_unique_constraint(
        "uq_tasks_client_request",
        "tasks",
        ["tenant_id", "user_id", "client_request_id"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_tasks_client_request", "tasks", type_="unique")
    op.drop_column("tasks", "client_request_id")
