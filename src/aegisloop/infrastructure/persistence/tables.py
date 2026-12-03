"""SQLAlchemy Core table definitions mirroring the Alembic migrations.

Definitions here are for queries only; schema changes belong in migrations/versions.
"""

import sqlalchemy as sa

metadata = sa.MetaData()

tasks = sa.Table(
    "tasks",
    metadata,
    sa.Column("id", sa.String(36), primary_key=True),
    sa.Column("tenant_id", sa.String(100), nullable=False),
    sa.Column("user_id", sa.String(100), nullable=False),
    sa.Column("goal", sa.Text(), nullable=False),
    sa.Column("status", sa.String(30), nullable=False),
    sa.Column("harness_version", sa.String(100), nullable=False),
    sa.Column("model_config", sa.JSON(), nullable=False),
    sa.Column("budget", sa.JSON(), nullable=False),
    sa.Column("tokens_used", sa.BigInteger(), nullable=False, server_default="0"),
    sa.Column("tool_calls_used", sa.Integer(), nullable=False, server_default="0"),
    sa.Column("cost_micros", sa.BigInteger(), nullable=False, server_default="0"),
    sa.Column("version", sa.Integer(), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("client_request_id", sa.String(200), nullable=True),
)

task_events = sa.Table(
    "task_events",
    metadata,
    sa.Column("task_id", sa.String(64), primary_key=True),
    sa.Column("event_seq", sa.BigInteger(), primary_key=True),
    sa.Column("event_id", sa.String(36), nullable=False),
    sa.Column("event_type", sa.String(50), nullable=False),
    sa.Column("payload", sa.JSON(), nullable=False),
    sa.Column("schema_version", sa.Integer(), nullable=False),
    sa.Column("fencing_token", sa.BigInteger(), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
)

task_attempts = sa.Table(
    "task_attempts",
    metadata,
    sa.Column("id", sa.String(36), primary_key=True),
    sa.Column("task_id", sa.String(36), nullable=False),
    sa.Column("status", sa.String(30), nullable=False),
    sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("lease_owner", sa.String(100), nullable=True),
    sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("fencing_token", sa.BigInteger(), nullable=False),
    sa.Column("retry_count", sa.Integer(), nullable=False),
    sa.Column("priority", sa.Integer(), nullable=False, server_default="0"),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
)

checkpoints = sa.Table(
    "checkpoints",
    metadata,
    sa.Column("task_id", sa.String(36), primary_key=True),
    sa.Column("last_event_seq", sa.BigInteger(), nullable=False),
    sa.Column("state_json", sa.JSON(), nullable=False),
    sa.Column("state_hash", sa.String(64), nullable=False),
    sa.Column("harness_version", sa.String(100), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
)

tool_invocations = sa.Table(
    "tool_invocations",
    metadata,
    sa.Column("idempotency_key", sa.String(200), primary_key=True),
    sa.Column("request_hash", sa.String(64), nullable=False),
    sa.Column("status", sa.String(30), nullable=False),
    sa.Column("response_ref", sa.String(36), nullable=True),
    sa.Column("attempt_count", sa.Integer(), nullable=False),
    sa.Column("response_json", sa.JSON(), nullable=True),
    sa.Column("error_json", sa.JSON(), nullable=True),
    sa.Column("trace_id", sa.String(64), nullable=True),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
)

memory_records = sa.Table(
    "memory_records",
    metadata,
    sa.Column("id", sa.String(36), primary_key=True),
    sa.Column("tenant_id", sa.String(100), nullable=False),
    sa.Column("user_id", sa.String(100), nullable=False),
    sa.Column("kind", sa.String(50), nullable=False),
    sa.Column("content", sa.Text(), nullable=False),
    sa.Column("visibility", sa.String(20), nullable=False),
    sa.Column("memory_scope", sa.String(50), nullable=False),
    sa.Column("source_task_id", sa.String(36), nullable=False),
    sa.Column("source_event_seq", sa.BigInteger(), nullable=False),
    sa.Column("confidence", sa.Float(), nullable=False),
    sa.Column("supersedes", sa.String(36), nullable=True),
    sa.Column("superseded_by", sa.String(36), nullable=True),
    sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
)

outbox = sa.Table(
    "outbox",
    metadata,
    sa.Column("id", sa.String(36), primary_key=True),
    sa.Column("topic", sa.String(100), nullable=False),
    sa.Column("payload", sa.JSON(), nullable=False),
    sa.Column("attempts", sa.Integer(), nullable=False),
    sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
)

plan_requests = sa.Table(
    "plan_requests",
    metadata,
    sa.Column("id", sa.String(36), primary_key=True),
    sa.Column("tenant_id", sa.String(100), nullable=False),
    sa.Column("user_id", sa.String(100), nullable=False),
    sa.Column("subject", sa.String(100), nullable=False),
    sa.Column("scopes", sa.JSON(), nullable=False),
    sa.Column("roles", sa.JSON(), nullable=False),
    sa.Column("goal", sa.Text(), nullable=False),
    sa.Column("steps", sa.JSON(), nullable=False),
    sa.Column("status", sa.String(20), nullable=False),
    sa.Column("task_id", sa.String(36), nullable=True),
    sa.Column("result", sa.JSON(), nullable=True),
    sa.Column("rejection_reason", sa.Text(), nullable=False),
    sa.Column("harness_version", sa.String(100), nullable=False),
    sa.Column("model_config", sa.JSON(), nullable=False),
    sa.Column("budget", sa.JSON(), nullable=False),
    sa.Column("decided_by", sa.String(100), nullable=True),
    sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
)

message_delivery = sa.Table(
    "message_delivery",
    metadata,
    sa.Column("id", sa.String(36), primary_key=True),
    sa.Column("outbox_id", sa.String(36), nullable=False, unique=True),
    sa.Column("topic", sa.String(100), nullable=False),
    sa.Column("task_id", sa.String(36), nullable=True),
    sa.Column("tenant_id", sa.String(100), nullable=False),
    sa.Column("user_id", sa.String(100), nullable=False),
    sa.Column("in_reply_to", sa.String(100), nullable=True),
    sa.Column("status", sa.String(20), nullable=False),
    sa.Column("attempts", sa.Integer(), nullable=False, default=0),
    sa.Column("last_error", sa.Text(), nullable=False, default=""),
    sa.Column("attempted_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
)

approvals = sa.Table(
    "approvals",
    metadata,
    sa.Column("id", sa.String(36), primary_key=True),
    sa.Column("task_id", sa.String(36), nullable=False),
    sa.Column("tenant_id", sa.String(100), nullable=False),
    sa.Column("user_id", sa.String(100), nullable=False),
    sa.Column("action", sa.String(100), nullable=False),
    sa.Column("required_scope", sa.String(100), nullable=False),
    sa.Column("status", sa.String(30), nullable=False),
    sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("decided_by", sa.String(100), nullable=True),
    sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("escalated_to", sa.String(200), nullable=True),
    sa.Column("escalated_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("policy_version", sa.String(50), nullable=False),
    sa.Column("trace_id", sa.String(64), nullable=False),
)

audit_log = sa.Table(
    "audit_log",
    metadata,
    sa.Column("id", sa.String(36), primary_key=True),
    sa.Column("tenant_id", sa.String(100), nullable=False),
    sa.Column("user_id", sa.String(100), nullable=False),
    sa.Column("actor_subject", sa.String(100), nullable=False),
    sa.Column("action", sa.String(100), nullable=False),
    sa.Column("resource_type", sa.String(50), nullable=False),
    sa.Column("resource_id", sa.String(100), nullable=False),
    sa.Column("decision", sa.String(20), nullable=False),
    sa.Column("reason", sa.Text(), nullable=False),
    sa.Column("policy_version", sa.String(50), nullable=False),
    sa.Column("trace_id", sa.String(64), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("chain_seq", sa.BigInteger(), nullable=True),
    sa.Column("prev_hash", sa.String(64), nullable=True),
    sa.Column("entry_hash", sa.String(64), nullable=True),
)

tenants = sa.Table(
    "tenants",
    metadata,
    sa.Column("id", sa.String(100), primary_key=True),
    sa.Column("name", sa.String(200), nullable=False),
    sa.Column("plan", sa.String(50), nullable=False),
    sa.Column("isolation_mode", sa.String(50), nullable=False),
    sa.Column("status", sa.String(30), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
)

tenant_quotas = sa.Table(
    "tenant_quotas",
    metadata,
    sa.Column("tenant_id", sa.String(100), primary_key=True),
    sa.Column("max_concurrent_tasks", sa.Integer(), nullable=False),
    sa.Column("max_tasks_per_day", sa.Integer(), nullable=False),
    sa.Column("max_tokens_per_month", sa.BigInteger(), nullable=False),
    sa.Column("max_cost_micros_per_month", sa.BigInteger(), nullable=False),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
)

meter_events = sa.Table(
    "meter_events",
    metadata,
    sa.Column("id", sa.String(36), primary_key=True),
    sa.Column("tenant_id", sa.String(100), nullable=False),
    sa.Column("task_id", sa.String(36), nullable=False),
    sa.Column("step_seq", sa.BigInteger(), nullable=False),
    sa.Column("unit", sa.String(30), nullable=False),
    sa.Column("quantity", sa.BigInteger(), nullable=False),
    sa.Column("unit_price_micros", sa.Numeric(18, 6), nullable=False),
    sa.Column("price_version", sa.String(50), nullable=False),
    sa.Column("source", sa.String(100), nullable=False),
    sa.Column("trace_id", sa.String(64), nullable=False),
    sa.Column("day", sa.Date(), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
)

usage_ledger = sa.Table(
    "usage_ledger",
    metadata,
    sa.Column("tenant_id", sa.String(100), primary_key=True),
    sa.Column("day", sa.Date(), primary_key=True),
    sa.Column("input_tokens", sa.BigInteger(), nullable=False),
    sa.Column("output_tokens", sa.BigInteger(), nullable=False),
    sa.Column("tool_calls", sa.BigInteger(), nullable=False),
    sa.Column("storage_bytes", sa.BigInteger(), nullable=False),
    sa.Column("wall_ms", sa.BigInteger(), nullable=False),
    sa.Column("cost_micros", sa.BigInteger(), nullable=False),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
)

task_triggers = sa.Table(
    "task_triggers",
    metadata,
    sa.Column("id", sa.String(36), primary_key=True),
    sa.Column("tenant_id", sa.String(100), nullable=False),
    sa.Column("user_id", sa.String(100), nullable=False),
    sa.Column("goal", sa.String(10000), nullable=False),
    sa.Column("kind", sa.String(20), nullable=False),
    sa.Column("interval_seconds", sa.Integer(), nullable=False),
    sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("enabled", sa.Boolean(), nullable=False),
    sa.Column("harness_version", sa.String(100), nullable=False),
    sa.Column("model_config", sa.JSON(), nullable=False),
    sa.Column("budget", sa.JSON(), nullable=False),
    sa.Column("scopes", sa.JSON(), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
)

authz_grants = sa.Table(
    "authz_grants",
    metadata,
    sa.Column("tenant_id", sa.String(100), primary_key=True),
    sa.Column("subject", sa.String(200), primary_key=True),
    sa.Column("role", sa.String(32), primary_key=True),
    sa.Column("granted_by", sa.String(200), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
)
