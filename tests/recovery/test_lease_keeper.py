"""Lease keeper, step deadline and cancellation inside one worker process."""

import asyncio
from dataclasses import replace

import pytest

from aegisloop.domain.enums import EventType, TaskStatus
from aegisloop.domain.errors import StaleFencingToken, StepTimeout, TaskCancelled
from aegisloop.domain.models import utc_now
from aegisloop.domain.reducer import apply, empty_state
from aegisloop.execution.fenced import FencedEventStore
from aegisloop.execution.lease_keeper import LeaseKeeper
from aegisloop.execution.loop import AgentLoop
from aegisloop.execution.worker import AgentWorker
from aegisloop.infrastructure.artifacts import InMemoryArtifactStore
from aegisloop.infrastructure.persistence.in_memory import (
    InMemoryAttemptQueue,
    InMemoryEventStore,
)


async def _claimed(queue: InMemoryAttemptQueue, lease_seconds: int = 2):
    await queue.enqueue("task-1")
    attempt = await queue.claim("worker-a", now=utc_now(), lease_seconds=lease_seconds)
    assert attempt is not None
    return attempt


async def test_keeper_renews_a_lease_across_several_intervals() -> None:
    queue = InMemoryAttemptQueue()
    attempt = await _claimed(queue)

    keeper = LeaseKeeper(queue, attempt, interval_seconds=0.1, lease_seconds=2)
    async with keeper:
        await asyncio.sleep(0.55)
        assert keeper.assert_alive() is None

    assert keeper.heartbeats >= 4
    await queue.verify(attempt.id, "worker-a", attempt.fencing_token, now=utc_now())


async def test_keeper_marks_the_lease_lost_when_heartbeat_fails() -> None:
    queue = InMemoryAttemptQueue()
    attempt = await _claimed(queue)

    keeper = LeaseKeeper(queue, attempt, interval_seconds=0.1, lease_seconds=2)
    async with keeper:
        await queue.cancel_for_task("task-1")
        await asyncio.wait_for(keeper.wait_lost(), timeout=0.5)

    with pytest.raises(StaleFencingToken):
        keeper.assert_alive()


async def test_worker_keeps_a_long_handler_alive_and_completes() -> None:
    queue = InMemoryAttemptQueue()
    await queue.enqueue("task-1")
    ran = asyncio.Event()

    async def handler(attempt) -> None:
        await asyncio.sleep(0.6)
        ran.set()

    worker = AgentWorker(
        queue,
        "worker-a",
        lease_seconds=2,
        heartbeat_interval_seconds=0.1,
        handler=handler,
    )
    attempt = await worker.run_once()
    assert attempt is not None
    assert ran.is_set()

    # A completed attempt is no longer claimable by anyone else.
    assert await queue.claim("worker-b", now=utc_now(), lease_seconds=2) is None


async def test_worker_cancels_the_handler_when_the_lease_is_taken() -> None:
    queue = InMemoryAttemptQueue()
    await queue.enqueue("task-1")
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def handler(attempt) -> None:
        started.set()
        try:
            await asyncio.sleep(1.5)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    worker = AgentWorker(
        queue,
        "worker-a",
        lease_seconds=2,
        heartbeat_interval_seconds=0.1,
        handler=handler,
    )
    task = asyncio.create_task(worker.run_once())
    await asyncio.wait_for(started.wait(), timeout=1)
    await queue.cancel_for_task("task-1")

    with pytest.raises(StaleFencingToken):
        await asyncio.wait_for(task, timeout=1)
    assert cancelled.is_set()


class _SlowModel:
    def __init__(self, delay: float, result: dict | None = None) -> None:
        self.delay = delay
        self.result = result or {"type": "final_answer", "content": "ok"}
        self.calls = 0

    async def invoke(self, request: dict) -> dict:
        self.calls += 1
        await asyncio.sleep(self.delay)
        return self.result


async def _loop(step_timeout: float | None, model, guard=None) -> tuple[AgentLoop, object]:
    events = InMemoryEventStore()
    queue = InMemoryAttemptQueue()
    await events.append("task-1", 0, EventType.TASK_CREATED, {"goal": "g"})
    state = apply(empty_state("task-1"), [e async for e in events.stream_after("task-1", 0)][0])
    await queue.enqueue("task-1")
    attempt = await queue.claim("worker-a", now=utc_now(), lease_seconds=10)
    assert attempt is not None
    loop = AgentLoop(
        FencedEventStore(events, queue),
        model,
        InMemoryArtifactStore(),
        step_timeout=step_timeout,
        guard=guard,
    )
    return loop, (state, attempt)


async def test_step_timeout_commits_nothing() -> None:
    model = _SlowModel(delay=0.4)
    loop, (state, attempt) = await _loop(0.05, model)

    with pytest.raises(StepTimeout):
        await loop.step(attempt, state, now=utc_now())

    assert model.calls == 1
    assert state.last_event_seq == 1


async def test_canceling_state_stops_before_any_model_call() -> None:
    model = _SlowModel(delay=0)
    loop, (state, attempt) = await _loop(None, model)
    canceling = replace(state, status=TaskStatus.CANCELING)

    with pytest.raises(TaskCancelled):
        await loop.step(attempt, canceling, now=utc_now())

    assert model.calls == 0


async def test_guard_runs_before_every_step() -> None:
    model = _SlowModel(delay=0)
    calls: list[str] = []

    def guard() -> None:
        calls.append("checked")

    loop, (state, attempt) = await _loop(None, model, guard=guard)
    new_state = await loop.step(attempt, state, now=utc_now())

    assert calls == ["checked"]
    assert new_state.model_calls == 1
