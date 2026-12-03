"""Wake SSE streams on task event commits with LISTEN/NOTIFY.

Revision ID: 0018_event_notify
Revises: 0017_approval_escalation
"""

from alembic import op

revision = "0018_event_notify"
down_revision = "0017_approval_escalation"
branch_labels = None
depends_on = None

CHANNEL = "aegisloop_events"


def upgrade() -> None:
    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION aegisloop_notify_task_event() RETURNS trigger AS $$
        BEGIN
            PERFORM pg_notify('{CHANNEL}', NEW.task_id);
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER task_events_notify
        AFTER INSERT ON task_events
        FOR EACH ROW EXECUTE FUNCTION aegisloop_notify_task_event();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS task_events_notify ON task_events;")
    op.execute("DROP FUNCTION IF EXISTS aegisloop_notify_task_event();")
