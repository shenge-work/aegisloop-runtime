"""Reducer determinism: same events, same state, same hash."""

import pytest

from aegisloop.domain.enums import EventType, TaskStatus
from aegisloop.domain.models import TaskEvent
from aegisloop.domain.reducer import ReducerError, apply, empty_state, state_hash


def event(seq: int, event_type: EventType, payload: dict | None = None) -> TaskEvent:
    return TaskEvent(task_id="task-1", event_seq=seq, event_type=event_type, payload=payload or {})


def stream() -> list[TaskEvent]:
    return [
        event(
            1,
            EventType.TASK_CREATED,
            {"goal": "research", "harness_version": "h1-basic-v1", "budget": {"max_tokens": 10}},
        ),
        event(2, EventType.TASK_STARTED),
        event(
            3, EventType.MODEL_RESULT_COMMITTED, {"inline": {"type": "plan"}, "sha256": "a" * 64}
        ),
        event(
            4, EventType.TOOL_RESULT_COMMITTED, {"artifact_uri": "local://b", "sha256": "b" * 64}
        ),
        event(5, EventType.TASK_CANCELED, {"previous_status": "RUNNING", "status": "CANCELED"}),
    ]


def reduce_all(events: list[TaskEvent]):
    state = empty_state("task-1")
    for item in events:
        state = apply(state, item)
    return state


def test_state_reflects_the_event_stream() -> None:
    state = reduce_all(stream())
    assert state.goal == "research"
    assert state.status == TaskStatus.CANCELED
    assert state.model_calls == 1
    assert state.tool_calls == 1
    assert [step.kind for step in state.steps] == ["model", "tool"]
    assert state.last_event_seq == 5


def test_replay_is_byte_for_byte_stable() -> None:
    first = state_hash(reduce_all(stream()))
    second = state_hash(reduce_all(stream()))
    assert first == second


def test_gap_in_sequence_is_rejected() -> None:
    state = empty_state("task-1")
    state = apply(state, event(1, EventType.TASK_CREATED, {"goal": "g", "harness_version": "h"}))
    with pytest.raises(ReducerError):
        apply(state, event(3, EventType.TASK_STARTED))


def test_unknown_event_type_is_rejected() -> None:
    state = empty_state("task-1")
    with pytest.raises(ReducerError):
        # A non-enum value cannot be silently ignored: replay must fail loudly.
        apply(state, TaskEvent(task_id="task-1", event_seq=1, event_type="UNKNOWN", payload={}))


def test_cross_task_application_is_rejected() -> None:
    state = empty_state("task-1")
    with pytest.raises(ReducerError):
        apply(
            state,
            TaskEvent(task_id="task-2", event_seq=1, event_type=EventType.TASK_STARTED, payload={}),
        )
