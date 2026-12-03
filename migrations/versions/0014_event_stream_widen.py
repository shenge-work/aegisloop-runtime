"""Widen the event stream key so plan:<id> streams fit beside task ids.

Revision ID: 0014_stream
Revises: 0013_plans
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0014_stream"
down_revision: str | None = "0013_plans"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE task_events ALTER COLUMN task_id TYPE varchar(64)")


def downgrade() -> None:
    op.execute("ALTER TABLE task_events ALTER COLUMN task_id TYPE varchar(36)")
