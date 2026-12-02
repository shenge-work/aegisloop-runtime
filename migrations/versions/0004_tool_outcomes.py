"""Tool invocation outcomes and Outbox dispatch bookkeeping.

Revision ID: 0004
Revises: 0003_attempt_lease
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0004_tool_outcomes"
down_revision: str | None = "0003_attempt_lease"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tool_invocations", sa.Column("response_json", sa.JSON(), nullable=True))
    op.add_column("tool_invocations", sa.Column("error_json", sa.JSON(), nullable=True))
    op.add_column("tool_invocations", sa.Column("trace_id", sa.String(64), nullable=True))
    op.add_column("outbox", sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    op.drop_column("outbox", "attempts")
    op.drop_column("tool_invocations", "trace_id")
    op.drop_column("tool_invocations", "error_json")
    op.drop_column("tool_invocations", "response_json")
