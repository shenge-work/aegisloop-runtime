"""Delivery receipts: one row per outbox message, linked back to its task.

Revision ID: 0012_delivery
Revises: 0011_schedule
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0012_delivery"
down_revision: str | None = "0011_schedule"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS message_delivery (
            id varchar(36) PRIMARY KEY,
            outbox_id varchar(36) NOT NULL UNIQUE,
            topic varchar(100) NOT NULL,
            task_id varchar(36),
            tenant_id varchar(100) NOT NULL,
            user_id varchar(100) NOT NULL,
            in_reply_to varchar(100),
            status varchar(20) NOT NULL,
            attempts integer NOT NULL DEFAULT 0,
            last_error text NOT NULL DEFAULT '',
            attempted_at timestamptz,
            delivered_at timestamptz,
            created_at timestamptz NOT NULL,
            updated_at timestamptz NOT NULL
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_message_delivery_task ON message_delivery (task_id)")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_message_delivery_status "
        "ON message_delivery (status, updated_at)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS message_delivery")
