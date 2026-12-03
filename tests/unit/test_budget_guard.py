"""Budget checks run before the model call, and usage lands in the event payload."""

import pytest

from aegisloop.domain.budget import ensure_model_budget, ensure_tool_budget
from aegisloop.domain.enums import EventType
from aegisloop.domain.errors import BudgetExhausted
from aegisloop.domain.models import Attempt, utc_now
from aegisloop.domain.reducer import TaskState, apply
from aegisloop.execution.fenced import FencedEventStore
from aegisloop.execution.loop import AgentLoop
from aegisloop.infrastructure.models.fake import FakeModelProvider
from aegisloop.infrastructure.persistence.in_memory import InMemoryAttemptQueue, InMemoryEventStore


def test_model_budget_blocks_at_the_limit() -> None:
    state = TaskState(task_id="t1", budget={"max_tokens": 100}, tokens_used=99)
    ensure_model_budget(state)


def test_model_budget_exhausted_carries_the_limit() -> None:
    state = TaskState(task_id="t1", budget={"max_tokens": 100}, tokens_used=100)
    with pytest.raises(BudgetExhausted) as caught:
        ensure_model_budget(state)
    assert caught.value.code == "BUDGET_EXHAUSTED"
    assert caught.value.limit_name == "max_tokens"
    assert caught.value.used == 100


def test_tool_budget_counts_completed_tool_calls() -> None:
    state = TaskState(task_id="t1", budget={"max_tool_calls": 2}, tool_calls_used=1)
    ensure_tool_budget(state)
    with pytest.raises(BudgetExhausted):
        ensure_tool_budget(TaskState(task_id="t1", budget={"max_tool_calls": 0}))


def test_absent_budget_does_not_block() -> None:
    ensure_model_budget(TaskState(task_id="t1"))
    ensure_tool_budget(TaskState(task_id="t1"))


async def test_reducer_accumulates_openai_and_normalized_usage() -> None:
    queue = InMemoryAttemptQueue()
    events = InMemoryEventStore()
    await queue.enqueue("t1")
    attempt = await queue.claim("worker", now=utc_now(), lease_seconds=60)
    assert isinstance(attempt, Attempt)

    model = FakeModelProvider(
        [
            {
                "type": "final_answer",
                "content": "one",
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
            {
                "type": "final_answer",
                "content": "two",
                "usage": {"input_tokens": 4, "output_tokens": 3},
            },
        ]
    )
    loop = AgentLoop(FencedEventStore(events, queue), model, None)  # type: ignore[arg-type]
    state = TaskState(task_id="t1", goal="g", budget={"max_tokens": 1_000})

    state = await loop.step(attempt, state)
    assert state.tokens_used == 15
    state = await loop.step(attempt, state)
    assert state.tokens_used == 22
    assert state.model_calls == 2


async def test_exhausted_budget_commits_task_failed_without_calling_the_model() -> None:
    queue = InMemoryAttemptQueue()
    events = InMemoryEventStore()
    await queue.enqueue("t1")
    attempt = await queue.claim("worker", now=utc_now(), lease_seconds=60)
    assert isinstance(attempt, Attempt)

    model = FakeModelProvider([{"type": "final_answer", "content": "should not run"}])
    loop = AgentLoop(FencedEventStore(events, queue), model, None)  # type: ignore[arg-type]
    state = TaskState(task_id="t1", budget={"max_tokens": 100}, tokens_used=100)

    with pytest.raises(BudgetExhausted):
        await loop.step(attempt, state)

    assert model.requests == []
    committed = [event async for event in events.stream_after("t1")]
    assert [event.event_type for event in committed] == [EventType.TASK_FAILED]
    failed = apply(TaskState(task_id="t1"), committed[0])
    assert failed.status.value == "FAILED"
    assert failed.failure == {
        "code": "BUDGET_EXHAUSTED",
        "message": "max_tokens budget exhausted: used 100 of 100",
    }
