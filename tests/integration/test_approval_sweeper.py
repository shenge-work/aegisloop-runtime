"""A pending approval that expires closes the task instead of leaving it RUNNING."""

import os
import uuid
from datetime import timedelta

import pytest
import sqlalchemy as sa

from aegisloop.application.approvals import ApprovalService
from aegisloop.application.tasks import TaskService
from aegisloop.domain.models import utc_now
from aegisloop.execution.approval_sweeper import ApprovalSweeper
from aegisloop.infrastructure.persistence.governance import (
    PostgresApprovalStore,
    PostgresAuditStore,
)
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from aegisloop.security.identity import IdentityContext

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="AEGISLOOP_TEST_DATABASE_URL is not set"
)


def _analyst() -> IdentityContext:
    return IdentityContext(
        subject="tenant-a/analyst",
        tenant_id="tenant-a",
        user_id="analyst",
        scopes=frozenset({"tools:write"}),
        session_id=None,
        policy_version="test",
    )


async def test_expired_approval_fails_the_task() -> None:
    db = PostgresDatabase(TEST_DATABASE_URL)
    try:
        async with db.sessionmaker() as session, session.begin():
            await session.execute(
                sa.text("TRUNCATE tasks, task_events, task_attempts, approvals, audit_log")
            )
        service = TaskService(unit_of_work=db.unit_of_work, attempts=db.attempt_queue)
        task = await service.create_task(
            _analyst(),
            goal="needs a write approval",
            client_request_id=f"approval-{uuid.uuid4().hex[:8]}",
            harness_version="h1-basic-v1",
            model_config={"provider": "fake"},
            budget={"max_tokens": 100},
        )
        approvals = ApprovalService(
            PostgresApprovalStore(db.sessionmaker), PostgresAuditStore(db.sessionmaker)
        )
        approval = await approvals.request(
            _analyst(),
            task,
            action="write_report",
            required_scope="tools:write",
            trace_id=task.id,
        )
        async with db.sessionmaker() as session, session.begin():
            await session.execute(
                sa.text("UPDATE approvals SET expires_at = :past WHERE id = :id"),
                {"past": utc_now() - timedelta(seconds=1), "id": approval.id},
            )

        expired = await ApprovalSweeper(db.sessionmaker).sweep(utc_now())
        assert expired == 1

        async with db.sessionmaker() as session:
            status = (
                await session.execute(
                    sa.text("SELECT status FROM approvals WHERE id = :id"),
                    {"id": approval.id},
                )
            ).scalar_one()
            task_status = (
                await session.execute(
                    sa.text("SELECT status FROM tasks WHERE id = :id"), {"id": task.id}
                )
            ).scalar_one()
            event_type = (
                await session.execute(
                    sa.text(
                        "SELECT event_type FROM task_events WHERE task_id = :id "
                        "ORDER BY event_seq DESC LIMIT 1"
                    ),
                    {"id": task.id},
                )
            ).scalar_one()
        assert status == "EXPIRED"
        assert task_status == "FAILED"
        assert event_type == "APPROVAL_EXPIRED"
    finally:
        await db.dispose()
