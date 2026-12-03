"""Persist tenant role grants.

Revision ID: 0015_grants
Revises: 0014_stream
Create Date: 2026-12-03
"""

import sqlalchemy as sa
from alembic import op

revision = "0015_grants"
down_revision = "0014_stream"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "authz_grants",
        sa.Column("tenant_id", sa.String(100), nullable=False),
        sa.Column("subject", sa.String(200), nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("granted_by", sa.String(200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "subject", "role"),
    )


def downgrade() -> None:
    op.drop_table("authz_grants")
