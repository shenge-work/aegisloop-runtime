"""One open attempt per task: duplicate enqueue must fail, not double-run.

Revision ID: 0009_open_attempt_unique
Revises: 0008_budget_usage
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009_open_attempt_unique"
down_revision: str | None = "0008_budget_usage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE UNIQUE INDEX uq_task_open_attempt ON task_attempts (task_id)
        WHERE status IN ('QUEUED', 'LEASED', 'RUNNING', 'RETRY_SCHEDULED')
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_task_open_attempt")
