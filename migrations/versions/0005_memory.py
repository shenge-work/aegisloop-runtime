"""Long-term memory with pgvector and tombstones.

Revision ID: 0005
Revises: 0004_tool_outcomes
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0005_memory"
down_revision: str | None = "0004_tool_outcomes"
branch_labels = None
depends_on = None

DIM = 8


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "memory_records",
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
    op.execute(f"ALTER TABLE memory_records ADD COLUMN embedding vector({DIM})")
    op.execute(
        "CREATE INDEX ix_memory_scope ON memory_records "
        "(tenant_id, user_id, memory_scope, visibility)"
    )


def downgrade() -> None:
    op.drop_table("memory_records")
