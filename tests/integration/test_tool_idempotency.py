"""A tool call is executed once per idempotency key, even across a crash."""

import os
from datetime import timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine

from aegisloop.application.tool_executor import ToolCallInFlight, ToolExecutor
from aegisloop.domain.errors import Conflict, ReconcileRequired
from aegisloop.domain.models import utc_now
from aegisloop.domain.tool import ToolInvocationStatus
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from aegisloop.infrastructure.persistence.tool_calls import (
    InMemoryToolInvocationStore,
    PostgresToolInvocationStore,
)
from aegisloop.tools.gateway import build_idempotency_key, request_hash

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")
KEY = build_idempotency_key("tenant-a", "task-1", 1, "search")
REQUEST = {"query": "aegis"}
REQUEST_HASH = request_hash(REQUEST)


class NonRetryableTool:
    """A payment-like call: repeating it is worse than admitting uncertainty."""

    retry_safe = False

    def __init__(self) -> None:
        self.calls = 0

    async def invoke(self, request, idempotency_key):
        self.calls += 1
        return {"charged": True}


class SideEffectTool:
    """Stands in for an external system that deduplicates on the idempotency key."""

    def __init__(self) -> None:
        self.calls = 0
        self.effects: dict[str, int] = {}

    async def invoke(self, request, idempotency_key):
        self.calls += 1
        self.effects.setdefault(idempotency_key, len(self.effects) + 1)
        return {"effect": self.effects[idempotency_key], "query": request["query"]}


@pytest.fixture(params=["memory", "postgres"])
async def store(request):
    if request.param == "memory":
        yield InMemoryToolInvocationStore()
        return
    if not TEST_DATABASE_URL:
        pytest.skip("AEGISLOOP_TEST_DATABASE_URL is not set; skipping PostgreSQL tool run")
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    async with engine.begin() as connection:
        await connection.execute(sa.text("TRUNCATE tool_invocations, outbox"))
    await engine.dispose()
    database = PostgresDatabase(TEST_DATABASE_URL)
    try:
        yield PostgresToolInvocationStore(database.sessionmaker)
    finally:
        await database.dispose()


async def test_retry_returns_cached_result_without_second_call(store) -> None:
    tool = SideEffectTool()
    executor = ToolExecutor(store)

    first = await executor.execute(KEY, {"query": "aegis"}, tool)
    second = await executor.execute(KEY, {"query": "aegis"}, tool)

    assert tool.calls == 1
    assert first == second
    record, _ = await store.begin(KEY, REQUEST_HASH, now=utc_now(), stale_after_seconds=300)
    assert record.status is ToolInvocationStatus.SUCCEEDED


async def test_same_key_with_a_different_request_is_rejected(store) -> None:
    tool = SideEffectTool()
    executor = ToolExecutor(store)
    await executor.execute(KEY, {"query": "aegis"}, tool)

    with pytest.raises(Conflict):
        await executor.execute(KEY, {"query": "something else"}, tool)
    assert tool.calls == 1


async def test_live_call_in_flight_blocks_the_second_caller(store) -> None:
    now = utc_now()
    await store.begin(KEY, REQUEST_HASH, now=now, stale_after_seconds=300)

    tool = SideEffectTool()
    executor = ToolExecutor(store, clock=lambda: now + timedelta(seconds=1))
    with pytest.raises(ToolCallInFlight):
        await executor.execute(KEY, {"query": "aegis"}, SideEffectTool())
    assert tool.calls == 0


async def test_stale_call_is_resumed_and_the_effect_stays_single(store) -> None:
    start = utc_now()
    # A worker wrote STARTED, then vanished before recording the outcome.
    await store.begin(KEY, REQUEST_HASH, now=start, stale_after_seconds=300)

    tool = SideEffectTool()
    later = start + timedelta(minutes=10)
    executor = ToolExecutor(store, stale_after_seconds=300, clock=lambda: later)
    result = await executor.execute(KEY, {"query": "aegis"}, tool)

    assert tool.calls == 1, "the resumed worker calls the tool exactly once"
    assert len(tool.effects) == 1, "the external system saw a single effect for this key"
    assert result["query"] == "aegis"

    record, _ = await store.begin(
        KEY, REQUEST_HASH, now=later + timedelta(seconds=1), stale_after_seconds=300
    )
    assert record.status is ToolInvocationStatus.SUCCEEDED
    assert record.attempt_count == 2, "the crash and the resume are both recorded"


async def test_non_retryable_crash_goes_to_reconcile_without_a_second_charge(store) -> None:
    start = utc_now()
    await store.begin(KEY, REQUEST_HASH, now=start, stale_after_seconds=300)

    later = start + timedelta(minutes=10)
    executor = ToolExecutor(store, stale_after_seconds=300, clock=lambda: later)
    tool = NonRetryableTool()

    with pytest.raises(ReconcileRequired):
        await executor.execute(KEY, REQUEST, tool)
    assert tool.calls == 0, "an unconfirmable call must not be repeated"

    record = await store.get(KEY)
    assert record is not None
    assert record.status is ToolInvocationStatus.UNKNOWN
    assert record.error is not None and record.error["type"] == "ReconcileRequired"
    assert record.attempt_count == 2

    await executor.resolve(KEY, {"charged": True})
    cached = await executor.execute(KEY, REQUEST, tool)
    assert cached == {"charged": True}
    assert tool.calls == 0, "resolved calls read the recorded outcome"
