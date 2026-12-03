"""Scheduling and triggers: attempt priority, durable task triggers.

Revision ID: 0011_schedule
Revises: 0010_kernel
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0011_schedule"
down_revision: str | None = "0010_kernel"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE task_attempts ADD COLUMN IF NOT EXISTS priority integer NOT NULL DEFAULT 0"
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS task_triggers (
            id varchar(36) PRIMARY KEY,
            tenant_id varchar(100) NOT NULL,
            user_id varchar(100) NOT NULL,
            goal varchar(10000) NOT NULL,
            kind varchar(20) NOT NULL,
            interval_seconds integer NOT NULL,
            next_run_at timestamptz NOT NULL,
            enabled boolean NOT NULL DEFAULT true,
            harness_version varchar(100) NOT NULL,
            model_config jsonb NOT NULL DEFAULT '{}'::jsonb,
            budget jsonb NOT NULL DEFAULT '{}'::jsonb,
            scopes jsonb NOT NULL DEFAULT '[]'::jsonb,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_task_triggers_due "
        "ON task_triggers (enabled, next_run_at)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_task_triggers_tenant ON task_triggers (tenant_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS task_triggers")
    op.execute("ALTER TABLE task_attempts DROP COLUMN IF EXISTS priority")
