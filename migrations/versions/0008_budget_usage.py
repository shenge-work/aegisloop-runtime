"""Expose accumulated token and tool usage on the task read model.

Revision ID: 0008_budget_usage
Revises: 0007_lease_heartbeat
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_budget_usage"
down_revision: str | None = "0007_lease_heartbeat"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "tasks", sa.Column("tokens_used", sa.BigInteger(), nullable=False, server_default="0")
    )
    op.add_column(
        "tasks", sa.Column("tool_calls_used", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column(
        "tasks", sa.Column("cost_micros", sa.BigInteger(), nullable=False, server_default="0")
    )


def downgrade() -> None:
    op.drop_column("tasks", "cost_micros")
    op.drop_column("tasks", "tool_calls_used")
    op.drop_column("tasks", "tokens_used")
