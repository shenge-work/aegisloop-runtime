"""Configurable memory embeddings.

Revision ID: 0016_memory_embedding
Revises: 0015_grants
Create Date: 2026-12-03

The original column was a fixed ``vector(8)`` placeholder. Real embedders have
different dimensions, so the column becomes unconstrained and every row records
which model produced it. Legacy rows keep ``legacy-8`` and are excluded from new
recall because the query filters on the current embedding model.
"""

import sqlalchemy as sa
from alembic import op

revision = "0016_memory_embedding"
down_revision = "0015_grants"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE memory_records ADD COLUMN embedding_v2 vector")
    op.execute("UPDATE memory_records SET embedding_v2 = embedding")
    op.execute("ALTER TABLE memory_records DROP COLUMN embedding")
    op.execute("ALTER TABLE memory_records RENAME COLUMN embedding_v2 TO embedding")
    op.add_column(
        "memory_records",
        sa.Column(
            "embedding_model",
            sa.String(100),
            nullable=False,
            server_default="legacy-8",
        ),
    )
    op.add_column(
        "memory_records",
        sa.Column("embedding_dim", sa.Integer(), nullable=False, server_default="8"),
    )
    op.create_index(
        "ix_memory_embedding_owner",
        "memory_records",
        ["tenant_id", "user_id", "embedding_model"],
    )


def downgrade() -> None:
    op.drop_index("ix_memory_embedding_owner", table_name="memory_records")
    op.drop_column("memory_records", "embedding_dim")
    op.drop_column("memory_records", "embedding_model")
    op.execute("ALTER TABLE memory_records ADD COLUMN embedding_v1 vector(8)")
    op.execute("UPDATE memory_records SET embedding_v1 = embedding")
    op.execute("ALTER TABLE memory_records DROP COLUMN embedding")
    op.execute("ALTER TABLE memory_records RENAME COLUMN embedding_v1 TO embedding")
