"""The harness against PostgreSQL: a real tool round-trip, metered, replay-safe."""

import asyncio
import os
import uuid

import pytest
import sqlalchemy as sa
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from aegisloop.application.metering import MeteringService
from aegisloop.application.tasks import TaskService
from aegisloop.application.tool_executor import ToolExecutor
from aegisloop.domain.enums import TaskStatus
from aegisloop.domain.models import utc_now
from aegisloop.domain.reducer import apply, empty_state
from aegisloop.execution.runner import TaskRunner
from aegisloop.harness.dispatcher import ToolDispatcher
from aegisloop.infrastructure.models.fake import FakeModelProvider
from aegisloop.infrastructure.persistence.governance import PostgresAuditStore
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase, PostgresEventStore
from aegisloop.infrastructure.persistence.tool_calls import PostgresToolInvocationStore
from aegisloop.infrastructure.tools import build_default_registry
from aegisloop.mcp.gateway import McpGateway
from aegisloop.observability.telemetry import METER_NAME, TRACER_NAME, Telemetry
from aegisloop.security.kernel import KernelContext
from aegisloop.security.policy import DefaultPolicyEngine
from aegisloop.security.tool_access import ToolAccessController

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="AEGISLOOP_TEST_DATABASE_URL is not set"
)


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


def _identity(*scopes: str) -> KernelContext:
    return KernelContext(
        subject="tenant-a/user-a",
        tenant_id="tenant-a",
        user_id="user-a",
        scopes=frozenset(scopes),
        session_id=None,
        policy_version="test",
        trace_id="trace-harness-1",
    )


def _dispatcher(database: PostgresDatabase, telemetry=None) -> ToolDispatcher:
    registry = build_default_registry()
    access = ToolAccessController(DefaultPolicyEngine())
    gateway = McpGateway(
        registry,
        access,
        ToolExecutor(PostgresToolInvocationStore(database.sessionmaker)),
        PostgresAuditStore(database.sessionmaker),
    )
    return ToolDispatcher(gateway, registry=registry, access=access, telemetry=telemetry)


def _metering() -> MeteringService:
    return MeteringService(
        input_price_micros=1000,
        output_price_micros=2000,
        price_version="test-prices-v1",
    )


async def _create(database: PostgresDatabase, *, scopes: tuple[str, ...]) -> str:
    service = TaskService(unit_of_work=database.unit_of_work, attempts=database.attempt_queue)
    task = await service.create_task(
        _identity(*scopes),
        goal="say hello through a tool",
        client_request_id=f"harness-{uuid.uuid4().hex[:8]}",
        harness_version="h1-basic-v1",
        model_config={"provider": "fake"},
        budget={"max_tokens": 5_000, "max_tool_calls": 2},
    )
    return task.id


async def _state(database: PostgresDatabase, task_id: str):
    async with database.sessionmaker() as session:
        events = [event async for event in PostgresEventStore(session).stream_after(task_id, 0)]
    state = empty_state(task_id)
    for event in events:
        state = apply(state, event)
    return state, events


async def test_a_tool_result_reenters_the_next_prompt(database) -> None:
    task_id = await _create(database, scopes=("tools:call",))
    model = FakeModelProvider(
        [
            {
                "type": "tool_call",
                "tool": "runtime.echo",
                "arguments": {"text": "hello"},
                "usage": {"prompt_tokens": 10, "completion_tokens": 2},
            },
            {
                "type": "final_answer",
                "content": "echoed hello",
                "usage": {"prompt_tokens": 12, "completion_tokens": 3},
            },
        ]
    )
    runner = TaskRunner(
        database.sessionmaker,
        model,
        max_steps=4,
        metering=_metering(),
        dispatcher=_dispatcher(database),
    )
    attempt = await database.attempt_queue.claim_task(
        task_id, "worker-a", now=utc_now(), lease_seconds=30
    )
    assert attempt is not None
    await runner.handle(attempt)

    state, events = await _state(database, task_id)
    assert state.status is TaskStatus.SUCCEEDED
    assert [event.event_type.name for event in events] == [
        "TASK_CREATED",
        "TASK_STARTED",
        "PROMPT_RENDERED",
        "MODEL_RESULT_COMMITTED",
        "TOOL_RESULT_COMMITTED",
        "PROMPT_RENDERED",
        "MODEL_RESULT_COMMITTED",
        "TASK_SUCCEEDED",
    ]
    assert state.tool_calls == 1
    assert state.model_calls == 2

    # The tool list reached the model, and the observation came back in the next prompt.
    first, second = model.requests
    assert any(tool["name"] == "runtime.echo" for tool in first["tools"])
    assert '"text": "hello"' in "\n".join(message["content"] for message in second["messages"])

    async with database.sessionmaker() as session:
        units = (
            await session.execute(
                sa.text(
                    "SELECT unit, COUNT(*) FROM meter_events WHERE task_id = :task GROUP BY unit"
                ),
                {"task": task_id},
            )
        ).all()
        ledger = (
            await session.execute(
                sa.text("SELECT COUNT(*) FROM usage_ledger WHERE tenant_id = 'tenant-a'")
            )
        ).scalar_one()
    assert {unit for unit, _count in units} == {"input_token", "output_token", "tool_call"}
    assert ledger == 1


async def test_a_caller_without_the_scope_never_sees_the_tool(database) -> None:
    task_id = await _create(database, scopes=())
    model = FakeModelProvider(
        [{"type": "tool_call", "tool": "runtime.echo", "arguments": {"text": "hello"}}]
    )
    runner = TaskRunner(database.sessionmaker, model, max_steps=2, dispatcher=_dispatcher(database))
    attempt = await database.attempt_queue.claim_task(
        task_id, "worker-b", now=utc_now(), lease_seconds=30
    )
    assert attempt is not None
    await runner.handle(attempt)

    state, _events = await _state(database, task_id)
    assert state.status is TaskStatus.FAILED
    assert state.failure is not None
    assert state.failure["code"] == "TOOL_NOT_AVAILABLE"
    assert model.requests[0]["tools"] == []


async def test_the_same_step_key_never_runs_the_tool_twice(database) -> None:
    dispatcher = _dispatcher(database)
    identity = _identity("tools:call")
    arguments = {"text": "once"}

    first = await dispatcher.dispatch(
        identity, task_id="task-replay", step_seq=3, name="runtime.echo", arguments=arguments
    )
    second = await dispatcher.dispatch(
        identity, task_id="task-replay", step_seq=3, name="runtime.echo", arguments=arguments
    )
    assert first.idempotency_key == second.idempotency_key
    assert first.result == second.result

    async with database.sessionmaker() as session:
        count = (
            await session.execute(
                sa.text(
                    "SELECT COUNT(*) FROM tool_invocations "
                    "WHERE idempotency_key = :key AND status = 'SUCCEEDED'"
                ),
                {"key": first.idempotency_key},
            )
        ).scalar_one()
    assert count == 1


async def test_a_worker_emits_task_step_and_tool_spans_with_metrics(database) -> None:
    exporter = InMemorySpanExporter()
    tracer_provider = TracerProvider()
    tracer_provider.add_span_processor(SimpleSpanProcessor(exporter))
    reader = InMemoryMetricReader()
    meter_provider = MeterProvider(metric_readers=[reader])
    telemetry = Telemetry(
        tracer=tracer_provider.get_tracer(TRACER_NAME),
        meter=meter_provider.get_meter(METER_NAME),
    )
    task_id = await _create(database, scopes=("tools:call",))
    model = FakeModelProvider(
        [
            {
                "type": "tool_call",
                "tool": "runtime.echo",
                "arguments": {"text": "hello"},
                "usage": {"prompt_tokens": 10, "completion_tokens": 2},
            },
            {
                "type": "final_answer",
                "content": "done",
                "usage": {"prompt_tokens": 12, "completion_tokens": 3},
            },
        ]
    )
    dispatcher = _dispatcher(database, telemetry=telemetry)
    runner = TaskRunner(
        database.sessionmaker,
        model,
        max_steps=4,
        dispatcher=dispatcher,
        telemetry=telemetry,
    )
    attempt = await database.attempt_queue.claim_task(
        task_id, "worker-t", now=utc_now(), lease_seconds=30
    )
    assert attempt is not None
    await runner.handle(attempt)

    spans = exporter.get_finished_spans()
    names = [span.name for span in spans]
    assert names.count("agent.step") == 2
    assert names.count("tool.call") == 1
    assert "task.attempt" in names
    step = next(span for span in spans if span.name == "agent.step")
    tool = next(span for span in spans if span.name == "tool.call")
    assert tool.parent is not None and tool.parent.span_id == step.context.span_id
    assert step.attributes["aegisloop.task_id"] == task_id

    reader.force_flush()
    data = reader.get_metrics_data()
    assert data is not None
    points = [
        (metric.name, dict(point.attributes), getattr(point, "value", None))
        for resource in data.resource_metrics
        for scope in resource.scope_metrics
        for metric in scope.metrics
        for point in metric.data.data_points
    ]
    terminal = [p for p in points if p[0] == "aegisloop.tasks.terminal"]
    assert terminal and terminal[0][1] == {"status": "succeeded"}
    assert sum(1 for p in points if p[0] == "aegisloop.model.calls") == 1


async def test_a_failed_task_trace_reconstructs_the_chain_from_one_id(database) -> None:
    from aegisloop.api.schemas import TaskTraceResponse

    task_id = await _create(database, scopes=())
    model = FakeModelProvider(
        [{"type": "tool_call", "tool": "runtime.echo", "arguments": {"text": "hi"}}]
    )
    runner = TaskRunner(database.sessionmaker, model, max_steps=2)
    attempt = await database.attempt_queue.claim_task(
        task_id, "worker-x", now=utc_now(), lease_seconds=30
    )
    assert attempt is not None
    await runner.handle(attempt)

    task = await TaskService(
        unit_of_work=database.unit_of_work, attempts=database.attempt_queue
    ).get_task(_identity(), task_id)
    _state_after, events = await _state(database, task_id)
    trace = TaskTraceResponse.from_events(task, events)

    assert trace.trace_id == "trace-harness-1"
    assert trace.status is TaskStatus.FAILED
    assert trace.events[0].event_type == "TASK_CREATED"
    assert trace.events[-1].event_type == "TASK_FAILED"
    assert [event.event_seq for event in trace.events] == list(range(1, len(events) + 1))


class _SlowModel:
    async def invoke(self, request: dict) -> dict:
        await asyncio.sleep(30)
        return {"type": "final_answer", "content": "too late"}


class _SlowDispatcher:
    def __init__(self, delegate: ToolDispatcher) -> None:
        self._delegate = delegate

    def bindings_for(self, identity):
        return self._delegate.bindings_for(identity)

    def assess_for(self, identity, name):
        return self._delegate.assess_for(identity, name)

    async def dispatch(self, *args, **kwargs):
        await asyncio.sleep(30)


async def test_a_wedged_model_call_fails_the_task_at_the_step_deadline(database) -> None:
    task_id = await _create(database, scopes=("tools:call",))
    runner = TaskRunner(
        database.sessionmaker,
        _SlowModel(),
        max_steps=2,
        step_timeout_seconds=0.05,
    )
    attempt = await database.attempt_queue.claim_task(
        task_id, "worker-model-timeout", now=utc_now(), lease_seconds=30
    )
    assert attempt is not None
    await runner.handle(attempt)

    state, events = await _state(database, task_id)
    assert state.status is TaskStatus.FAILED
    assert state.failure is not None
    assert state.failure["code"] == "STEP_TIMEOUT"
    assert state.failure["step_seq"] == 1
    assert [event.event_type.name for event in events] == [
        "TASK_CREATED",
        "TASK_STARTED",
        "PROMPT_RENDERED",
        "TASK_FAILED",
    ]


async def test_a_wedged_tool_call_parks_for_reconciliation(database) -> None:
    task_id = await _create(database, scopes=("tools:call",))
    model = FakeModelProvider(
        [{"type": "tool_call", "tool": "runtime.echo", "arguments": {"text": "slow"}}]
    )
    runner = TaskRunner(
        database.sessionmaker,
        model,
        max_steps=2,
        dispatcher=_SlowDispatcher(_dispatcher(database)),
        step_timeout_seconds=0.05,
    )
    attempt = await database.attempt_queue.claim_task(
        task_id, "worker-tool-timeout", now=utc_now(), lease_seconds=30
    )
    assert attempt is not None
    await runner.handle(attempt)

    state, events = await _state(database, task_id)
    assert state.status is TaskStatus.FAILED
    assert state.failure is not None
    assert state.failure["code"] == "RECONCILE_REQUIRED"
    assert state.failure["tool"] == "runtime.echo"
    assert state.tool_calls == 0
    assert "TOOL_RESULT_COMMITTED" not in [event.event_type.name for event in events]
