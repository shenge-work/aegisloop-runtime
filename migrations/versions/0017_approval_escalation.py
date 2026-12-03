"""Approval escalation: record who was escalated to and when.

Revision ID: 0017_approval_escalation
Revises: 0016_memory_embedding
"""

import sqlalchemy as sa
from alembic import op

revision = "0017_approval_escalation"
down_revision = "0016_memory_embedding"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("approvals", sa.Column("escalated_to", sa.String(200), nullable=True))
    op.add_column("approvals", sa.Column("escalated_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("approvals", "escalated_at")
    op.drop_column("approvals", "escalated_to")
