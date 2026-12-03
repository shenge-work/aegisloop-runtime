"""Plan-level approval objects and their event stream.

Revision ID: 0013_plans
Revises: 0012_delivery
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0013_plans"
down_revision: str | None = "0012_delivery"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS plan_requests (
            id varchar(36) PRIMARY KEY,
            tenant_id varchar(100) NOT NULL,
            user_id varchar(100) NOT NULL,
            subject varchar(100) NOT NULL,
            scopes jsonb NOT NULL DEFAULT '[]'::jsonb,
            roles jsonb NOT NULL DEFAULT '[]'::jsonb,
            goal text NOT NULL,
            steps jsonb NOT NULL DEFAULT '[]'::jsonb,
            status varchar(20) NOT NULL,
            task_id varchar(36),
            result jsonb,
            rejection_reason text NOT NULL DEFAULT '',
            harness_version varchar(100) NOT NULL,
            model_config jsonb NOT NULL DEFAULT '{}'::jsonb,
            budget jsonb NOT NULL DEFAULT '{}'::jsonb,
            decided_by varchar(100),
            decided_at timestamptz,
            expires_at timestamptz NOT NULL,
            created_at timestamptz NOT NULL,
            updated_at timestamptz NOT NULL
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_plan_requests_tenant "
        "ON plan_requests (tenant_id, created_at)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_plan_requests_pending ON plan_requests (status, expires_at)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS plan_requests")
