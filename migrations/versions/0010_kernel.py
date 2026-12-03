"""Kernel tables: tenants, quotas, meter events, usage ledger, audit chain columns.

Revision ID: 0010_kernel
Revises: 0009_open_attempt_unique
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0010_kernel"
down_revision: str | None = "0009_open_attempt_unique"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS tenants (
            id varchar(100) PRIMARY KEY,
            name varchar(200) NOT NULL,
            plan varchar(50) NOT NULL DEFAULT 'dev',
            isolation_mode varchar(50) NOT NULL DEFAULT 'shared-schema',
            status varchar(30) NOT NULL DEFAULT 'active',
            created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS tenant_quotas (
            tenant_id varchar(100) PRIMARY KEY
                REFERENCES tenants(id) ON DELETE CASCADE,
            max_concurrent_tasks integer NOT NULL DEFAULT 8,
            max_tasks_per_day integer NOT NULL DEFAULT 500,
            max_tokens_per_month bigint NOT NULL DEFAULT 50000000,
            max_cost_micros_per_month bigint NOT NULL DEFAULT 50000000,
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS meter_events (
            id varchar(36) PRIMARY KEY,
            tenant_id varchar(100) NOT NULL,
            task_id varchar(36) NOT NULL,
            step_seq bigint NOT NULL DEFAULT 0,
            unit varchar(30) NOT NULL,
            quantity bigint NOT NULL,
            unit_price_micros numeric(18, 6) NOT NULL DEFAULT 0,
            price_version varchar(50) NOT NULL DEFAULT 'unpriced',
            source varchar(100) NOT NULL DEFAULT '',
            trace_id varchar(64) NOT NULL DEFAULT '',
            day date NOT NULL,
            created_at timestamptz NOT NULL
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_meter_events_tenant_day "
        "ON meter_events (tenant_id, day)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_meter_events_task_step "
        "ON meter_events (task_id, step_seq)"
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS usage_ledger (
            tenant_id varchar(100) NOT NULL,
            day date NOT NULL,
            input_tokens bigint NOT NULL DEFAULT 0,
            output_tokens bigint NOT NULL DEFAULT 0,
            tool_calls bigint NOT NULL DEFAULT 0,
            storage_bytes bigint NOT NULL DEFAULT 0,
            wall_ms bigint NOT NULL DEFAULT 0,
            cost_micros bigint NOT NULL DEFAULT 0,
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, day)
        )
        """
    )
    op.execute("ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS chain_seq bigint")
    op.execute("ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS prev_hash varchar(64)")
    op.execute("ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS entry_hash varchar(64)")
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_audit_chain_seq "
        "ON audit_log (tenant_id, chain_seq)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_audit_chain_seq")
    op.execute("ALTER TABLE audit_log DROP COLUMN IF EXISTS entry_hash")
    op.execute("ALTER TABLE audit_log DROP COLUMN IF EXISTS prev_hash")
    op.execute("ALTER TABLE audit_log DROP COLUMN IF EXISTS chain_seq")
    op.execute("DROP TABLE IF EXISTS usage_ledger")
    op.execute("DROP TABLE IF EXISTS meter_events")
    op.execute("DROP TABLE IF EXISTS tenant_quotas")
    op.execute("DROP TABLE IF EXISTS tenants")
