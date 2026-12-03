"""Approval-gated tools on PostgreSQL: park, decide, wake, consume, execute."""

import os
import uuid

import pytest
import sqlalchemy as sa

from aegisloop.application.approvals import ApprovalService
from aegisloop.application.metering import MeteringService
from aegisloop.application.tasks import TaskService
from aegisloop.application.tool_executor import ToolExecutor
from aegisloop.domain.enums import EventType, TaskStatus
from aegisloop.domain.models import utc_now
from aegisloop.domain.reducer import apply, empty_state
from aegisloop.execution.runner import TaskRunner
from aegisloop.harness.dispatcher import ToolDispatcher
from aegisloop.infrastructure.models.fake import FakeModelProvider
from aegisloop.infrastructure.persistence.approval_resume import PostgresApprovalResumer
from aegisloop.infrastructure.persistence.governance import (
    PostgresApprovalStore,
    PostgresAuditStore,
)
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase, PostgresEventStore
from aegisloop.infrastructure.persistence.tool_calls import PostgresToolInvocationStore
from aegisloop.mcp.gateway import McpGateway
from aegisloop.mcp.protocol import ToolDescriptor
from aegisloop.mcp.registry import LocalMcpServer, McpRegistry
from aegisloop.security.identity import IdentityContext
from aegisloop.security.policy import DefaultPolicyEngine, PolicyBundle, RiskLevel
from aegisloop.security.tool_access import ToolAccessController

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="AEGISLOOP_TEST_DATABASE_URL is not set"
)

WRITE_SCHEMA = {
    "type": "object",
    "properties": {"path": {"type": "string"}},
    "required": ["path"],
    "additionalProperties": False,
}


@pytest.fixture
async def database():
    assert TEST_DATABASE_URL is not None
    db = PostgresDatabase(TEST_DATABASE_URL)
    async with db.sessionmaker() as session, session.begin():
        await session.execute(
            sa.text(
                "TRUNCATE tasks, task_events, task_attempts, checkpoints, tool_invocations, "
                "memory_records, outbox, approvals, audit_log, meter_events, usage_ledger "
                "RESTART IDENTITY"
            )
        )
    try:
        yield db
    finally:
        await db.dispose()


def _owner() -> IdentityContext:
    return IdentityContext(
        subject="tenant-a/user-a",
        tenant_id="tenant-a",
        user_id="user-a",
        scopes=frozenset({"tools:call"}),
        session_id=None,
        policy_version="test",
    )


def _approver() -> IdentityContext:
    return IdentityContext(
        subject="tenant-a/user-b",
        tenant_id="tenant-a",
        user_id="user-b",
        scopes=frozenset({"approvals:decide"}),
        session_id=None,
        policy_version="test",
    )


def _dispatcher(database: PostgresDatabase) -> ToolDispatcher:
    registry = McpRegistry()
    server = LocalMcpServer(
        "fs",
        "1",
        [
            ToolDescriptor(
                name="write",
                description="Write a file",
                input_schema=WRITE_SCHEMA,
                required_scope="tools:call",
                risk="high",
            )
        ],
    )

    async def write(arguments: dict) -> dict:
        return {"written": arguments["path"]}

    server.register_handler("write", write)
    registry.register(server)

    bundle = PolicyBundle(version="bundle-v1", approval_threshold=RiskLevel.HIGH)
    access = ToolAccessController(DefaultPolicyEngine(bundle))
    gateway = McpGateway(
        registry,
        access,
        ToolExecutor(PostgresToolInvocationStore(database.sessionmaker)),
        PostgresAuditStore(database.sessionmaker),
    )
    return ToolDispatcher(gateway, registry=registry, access=access)


def _approvals(database: PostgresDatabase) -> ApprovalService:
    return ApprovalService(
        PostgresApprovalStore(database.sessionmaker),
        PostgresAuditStore(database.sessionmaker),
        resume=PostgresApprovalResumer(database.sessionmaker).resume,
    )


async def _create(database: PostgresDatabase) -> str:
    service = TaskService(unit_of_work=database.unit_of_work, attempts=database.attempt_queue)
    task = await service.create_task(
        _owner(),
        goal="write a file with approval",
        client_request_id=f"approval-{uuid.uuid4().hex[:8]}",
        harness_version="h1-basic-v1",
        model_config={"provider": "fake"},
        budget={"max_tokens": 5_000, "max_tool_calls": 2},
    )
    return task.id


def _runner(database: PostgresDatabase, model: FakeModelProvider) -> TaskRunner:
    return TaskRunner(
        database.sessionmaker,
        model,
        max_steps=4,
        metering=MeteringService(
            input_price_micros=1000, output_price_micros=2000, price_version="test"
        ),
        dispatcher=_dispatcher(database),
        approvals=_approvals(database),
    )


async def _events(database: PostgresDatabase, task_id: str):
    async with database.sessionmaker() as session:
        return [event async for event in PostgresEventStore(session).stream_after(task_id, 0)]


async def _state(database: PostgresDatabase, task_id: str):
    state = empty_state(task_id)
    for event in await _events(database, task_id):
        state = apply(state, event)
    return state


async def _count(database: PostgresDatabase, sql: str, **params) -> int:
    async with database.sessionmaker() as session:
        return int((await session.execute(sa.text(sql), params)).scalar_one())


async def test_a_high_risk_tool_parks_before_it_runs(database) -> None:
    task_id = await _create(database)
    model = FakeModelProvider(
        [
            {"type": "tool_call", "tool": "fs.write", "arguments": {"path": "/tmp/a"}},
            {"type": "final_answer", "content": "done"},
        ]
    )
    attempt = await database.attempt_queue.claim_task(
        task_id, "worker-a", now=utc_now(), lease_seconds=30
    )
    assert attempt is not None
    await _runner(database, model).handle(attempt)

    state = await _state(database, task_id)
    assert state.status is TaskStatus.WAITING_APPROVAL
    assert state.pending_action["tool"] == "fs.write"
    assert state.pending_action["arguments"] == {"path": "/tmp/a"}
    assert state.pending_action["risk"] == "high"
    approval_id = state.pending_action["approval_id"]

    assert await _count(database, "SELECT COUNT(*) FROM tool_invocations") == 0
    assert (
        await _count(
            database,
            "SELECT COUNT(*) FROM approvals WHERE id = :id AND status = 'PENDING'",
            id=approval_id,
        )
        == 1
    )
    types = [event.event_type for event in await _events(database, task_id)]
    assert EventType.APPROVAL_REQUESTED in types
    assert EventType.TOOL_RESULT_COMMITTED not in types


async def test_an_approved_call_runs_once_and_the_task_finishes(database) -> None:
    task_id = await _create(database)
    model = FakeModelProvider(
        [
            {"type": "tool_call", "tool": "fs.write", "arguments": {"path": "/tmp/a"}},
            {"type": "final_answer", "content": "done"},
        ]
    )
    attempt = await database.attempt_queue.claim_task(
        task_id, "worker-a", now=utc_now(), lease_seconds=30
    )
    assert attempt is not None
    await _runner(database, model).handle(attempt)
    await database.attempt_queue.complete(attempt.id, "worker-a", attempt.fencing_token)

    state = await _state(database, task_id)
    approval_id = state.pending_action["approval_id"]
    await _approvals(database).decide(_approver(), approval_id, approve=True, trace_id="trace-1")

    resumed = await database.attempt_queue.claim_task(
        task_id, "worker-b", now=utc_now(), lease_seconds=30
    )
    assert resumed is not None
    await _runner(database, model).handle(resumed)

    state = await _state(database, task_id)
    assert state.status is TaskStatus.SUCCEEDED
    assert state.tool_calls == 1
    assert state.model_calls == 2  # the approved call did not re-ask the model
    types = [event.event_type for event in await _events(database, task_id)]
    assert types[-4:] == [
        EventType.TOOL_RESULT_COMMITTED,
        EventType.PROMPT_RENDERED,
        EventType.MODEL_RESULT_COMMITTED,
        EventType.TASK_SUCCEEDED,
    ]
    assert (
        await _count(
            database,
            "SELECT COUNT(*) FROM approvals WHERE id = :id AND status = 'CONSUMED'",
            id=approval_id,
        )
        == 1
    )
    assert (
        await _count(database, "SELECT COUNT(*) FROM tool_invocations WHERE status = 'SUCCEEDED'")
        == 1
    )


async def test_a_rejection_closes_the_task_without_running_the_tool(database) -> None:
    task_id = await _create(database)
    model = FakeModelProvider(
        [{"type": "tool_call", "tool": "fs.write", "arguments": {"path": "/tmp/b"}}]
    )
    attempt = await database.attempt_queue.claim_task(
        task_id, "worker-a", now=utc_now(), lease_seconds=30
    )
    assert attempt is not None
    await _runner(database, model).handle(attempt)
    await database.attempt_queue.complete(attempt.id, "worker-a", attempt.fencing_token)

    state = await _state(database, task_id)
    await _approvals(database).decide(
        _approver(), state.pending_action["approval_id"], approve=False, trace_id="trace-2"
    )

    state = await _state(database, task_id)
    assert state.status is TaskStatus.FAILED
    assert state.failure["code"] == "APPROVAL_REJECTED"
    assert await _count(database, "SELECT COUNT(*) FROM tool_invocations") == 0
    assert (
        await _count(
            database,
            "SELECT COUNT(*) FROM task_attempts WHERE task_id = :task AND status != 'COMPLETED'",
            task=task_id,
        )
        == 0
    )


async def test_a_decision_that_races_the_worker_lease_still_wakes_the_task(database) -> None:
    task_id = await _create(database)
    model = FakeModelProvider(
        [
            {"type": "tool_call", "tool": "fs.write", "arguments": {"path": "/tmp/c"}},
            {"type": "final_answer", "content": "done"},
        ]
    )
    attempt = await database.attempt_queue.claim_task(
        task_id, "worker-a", now=utc_now(), lease_seconds=30
    )
    assert attempt is not None
    await _runner(database, model).handle(attempt)
    state = await _state(database, task_id)

    # The worker has not released its lease yet; the resumer must wake the same row.
    await _approvals(database).decide(
        _approver(), state.pending_action["approval_id"], approve=True, trace_id="trace-3"
    )
    assert (
        await _count(
            database, "SELECT COUNT(*) FROM task_attempts WHERE task_id = :task", task=task_id
        )
        == 1
    )

    resumed = await database.attempt_queue.claim_task(
        task_id, "worker-b", now=utc_now(), lease_seconds=30
    )
    assert resumed is not None
    await _runner(database, model).handle(resumed)

    assert (await _state(database, task_id)).status is TaskStatus.SUCCEEDED
    assert (
        await _count(database, "SELECT COUNT(*) FROM tool_invocations WHERE status = 'SUCCEEDED'")
        == 1
    )
