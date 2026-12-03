"""TTL-half escalation picks a second approver from tenant grants."""

import os
import uuid
from datetime import timedelta

import pytest
import sqlalchemy as sa

from aegisloop.application.approvals import ApprovalService
from aegisloop.application.tasks import TaskService
from aegisloop.domain.models import utc_now
from aegisloop.domain.roles import RoleGrant
from aegisloop.execution.approval_sweeper import ApprovalSweeper
from aegisloop.infrastructure.persistence.governance import (
    PostgresApprovalStore,
    PostgresAuditStore,
)
from aegisloop.infrastructure.persistence.grants import PostgresRoleGrantStore
from aegisloop.infrastructure.persistence.outbox import PostgresOutboxStore
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from aegisloop.infrastructure.persistence.tables import approvals as approvals_table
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


async def test_half_ttl_escalates_to_a_granted_approver() -> None:
    db = PostgresDatabase(TEST_DATABASE_URL)
    now = utc_now()
    try:
        async with db.sessionmaker() as session, session.begin():
            await session.execute(
                sa.text(
                    "TRUNCATE tasks, task_events, task_attempts, approvals, audit_log, "
                    "authz_grants, outbox, message_delivery"
                )
            )
        grants = PostgresRoleGrantStore(db.sessionmaker)
        await grants.grant(
            RoleGrant(
                tenant_id="tenant-a",
                subject="tenant-a/approver-b",
                role="approver",
                granted_by="tenant-a/admin",
                created_at=now,
            )
        )
        await grants.grant(
            RoleGrant(
                tenant_id="tenant-a",
                subject="tenant-a/analyst",
                role="operator",
                granted_by="tenant-a/admin",
                created_at=now,
            )
        )

        service = TaskService(unit_of_work=db.unit_of_work, attempts=db.attempt_queue)
        task = await service.create_task(
            _analyst(),
            goal="needs a write approval",
            client_request_id=f"escalate-{uuid.uuid4().hex[:8]}",
            harness_version="h1-basic-v1",
            model_config={"provider": "fake"},
            budget={"max_tokens": 100},
        )
        approval_service = ApprovalService(
            PostgresApprovalStore(db.sessionmaker), PostgresAuditStore(db.sessionmaker)
        )
        approval = await approval_service.request(
            _analyst(),
            task,
            action="write_report",
            required_scope="tools:write",
            trace_id=task.id,
        )
        async with db.sessionmaker() as session, session.begin():
            await session.execute(
                sa.text(
                    "UPDATE approvals SET requested_at = :start, expires_at = :end, "
                    "status = 'PENDING' WHERE id = :id"
                ),
                {
                    "start": now - timedelta(seconds=50),
                    "end": now + timedelta(seconds=50),
                    "id": approval.id,
                },
            )
            await session.execute(
                sa.text("UPDATE tasks SET status = 'WAITING_APPROVAL' WHERE id = :id"),
                {"id": task.id},
            )

        outbox = PostgresOutboxStore(db.sessionmaker)
        sweeper = ApprovalSweeper(
            db.sessionmaker,
            outbox=outbox,
            audit=PostgresAuditStore(db.sessionmaker),
            role_grants=grants,
        )
        assert await sweeper.sweep(now) == 1

        async with db.sessionmaker() as session:
            row = (
                (
                    await session.execute(
                        sa.select(
                            approvals_table.c.escalated_to,
                            approvals_table.c.escalated_at,
                            approvals_table.c.status,
                        ).where(approvals_table.c.id == approval.id)
                    )
                )
                .mappings()
                .one()
            )
            assert row["escalated_to"] == "tenant-a/approver-b"
            assert row["escalated_at"] is not None
            assert row["status"] == "PENDING"
            assert (
                await session.execute(
                    sa.text("SELECT status FROM tasks WHERE id = :id"), {"id": task.id}
                )
            ).scalar_one() == "WAITING_APPROVAL"
            assert (
                await session.execute(
                    sa.text(
                        "SELECT event_type FROM task_events WHERE task_id = :id "
                        "ORDER BY event_seq DESC LIMIT 1"
                    ),
                    {"id": task.id},
                )
            ).scalar_one() == "APPROVAL_ESCALATED"
            escalated = (
                (
                    await session.execute(
                        sa.text("SELECT payload FROM outbox WHERE topic = 'approval.escalated'")
                    )
                )
                .mappings()
                .one()
            )
            assert escalated["payload"]["escalated_to"] == "tenant-a/approver-b"
            audit_row = (
                (
                    await session.execute(
                        sa.text(
                            "SELECT action, decision, reason FROM audit_log "
                            "ORDER BY chain_seq DESC LIMIT 1"
                        )
                    )
                )
                .mappings()
                .one()
            )
            assert audit_row["action"] == "approval:escalated"
            assert audit_row["decision"] == "allow"

        assert await sweeper.sweep(now + timedelta(seconds=1)) == 0
    finally:
        await db.dispose()


async def test_half_ttl_without_a_second_approver_audits_denial() -> None:
    db = PostgresDatabase(TEST_DATABASE_URL)
    now = utc_now()
    try:
        async with db.sessionmaker() as session, session.begin():
            await session.execute(
                sa.text(
                    "TRUNCATE tasks, task_events, task_attempts, approvals, audit_log, "
                    "authz_grants, outbox, message_delivery"
                )
            )
        service = TaskService(unit_of_work=db.unit_of_work, attempts=db.attempt_queue)
        task = await service.create_task(
            _analyst(),
            goal="needs a write approval",
            client_request_id=f"escalate-{uuid.uuid4().hex[:8]}",
            harness_version="h1-basic-v1",
            model_config={"provider": "fake"},
            budget={"max_tokens": 100},
        )
        approval_service = ApprovalService(
            PostgresApprovalStore(db.sessionmaker), PostgresAuditStore(db.sessionmaker)
        )
        approval = await approval_service.request(
            _analyst(),
            task,
            action="write_report",
            required_scope="tools:write",
            trace_id=task.id,
        )
        async with db.sessionmaker() as session, session.begin():
            await session.execute(
                sa.text(
                    "UPDATE approvals SET requested_at = :start, expires_at = :end, "
                    "status = 'PENDING' WHERE id = :id"
                ),
                {
                    "start": now - timedelta(seconds=50),
                    "end": now + timedelta(seconds=50),
                    "id": approval.id,
                },
            )

        sweeper = ApprovalSweeper(
            db.sessionmaker,
            outbox=PostgresOutboxStore(db.sessionmaker),
            audit=PostgresAuditStore(db.sessionmaker),
            role_grants=PostgresRoleGrantStore(db.sessionmaker),
        )
        assert await sweeper.sweep(now) == 1

        async with db.sessionmaker() as session:
            assert (
                await session.execute(
                    sa.text("SELECT escalated_to FROM approvals WHERE id = :id"),
                    {"id": approval.id},
                )
            ).scalar_one() is None
            audit_row = (
                (
                    await session.execute(
                        sa.text(
                            "SELECT decision, reason FROM audit_log ORDER BY chain_seq DESC LIMIT 1"
                        )
                    )
                )
                .mappings()
                .one()
            )
            assert audit_row["decision"] == "deny"
            assert "no second approver" in audit_row["reason"]
    finally:
        await db.dispose()
