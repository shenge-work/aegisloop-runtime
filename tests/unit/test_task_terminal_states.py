"""Terminal task events: success, failure and approval expiry all reduce deterministically."""

import pytest

from aegisloop.domain.enums import EventType, TaskStatus
from aegisloop.domain.errors import InvalidTransition
from aegisloop.domain.models import TaskEvent
from aegisloop.domain.reducer import apply, empty_state, state_hash
from aegisloop.domain.state_machine import next_task_status


def _event(seq: int, event_type: EventType, payload: dict | None = None) -> TaskEvent:
    return TaskEvent(
        task_id="task-1",
        event_seq=seq,
        event_type=event_type,
        payload=payload or {},
    )


def _started() -> tuple:
    state = apply(empty_state("task-1"), _event(1, EventType.TASK_CREATED, {"goal": "g"}))
    state = apply(state, _event(2, EventType.TASK_STARTED))
    return state


def test_task_reaches_succeeded_after_start() -> None:
    state = _started()
    state = apply(state, _event(3, EventType.TASK_SUCCEEDED, {"model_calls": 2}))

    assert state.status is TaskStatus.SUCCEEDED
    assert state.failure is None
    assert state.last_event_seq == 3


def test_task_failure_keeps_a_reason() -> None:
    state = _started()
    state = apply(
        state,
        _event(
            3,
            EventType.TASK_FAILED,
            {"failure": {"code": "STEP_TIMEOUT", "message": "model call exceeded 45s"}},
        ),
    )

    assert state.status is TaskStatus.FAILED
    assert state.failure == {"code": "STEP_TIMEOUT", "message": "model call exceeded 45s"}


def test_task_failure_accepts_flat_code_and_message() -> None:
    state = _started()
    state = apply(state, _event(3, EventType.TASK_FAILED, {"code": "BUDGET_EXCEEDED"}))

    assert state.failure == {"code": "BUDGET_EXCEEDED", "message": ""}


def _waiting() -> tuple:
    state = _started()
    return apply(state, _event(3, EventType.APPROVAL_REQUESTED, {"action": "write_report"}))


def test_approval_request_waits_for_a_human() -> None:
    state = _waiting()

    assert state.status is TaskStatus.WAITING_APPROVAL
    assert state.waiting_approval is True


def test_approved_task_returns_to_running() -> None:
    state = apply(_waiting(), _event(4, EventType.APPROVAL_DECIDED, {"approved": True}))

    assert state.status is TaskStatus.RUNNING
    assert state.waiting_approval is False


def test_rejected_task_fails() -> None:
    state = apply(
        _waiting(),
        _event(4, EventType.APPROVAL_DECIDED, {"approved": False, "message": "unsafe"}),
    )

    assert state.status is TaskStatus.FAILED
    assert state.failure == {"code": "APPROVAL_REJECTED", "message": "unsafe"}


def test_approval_expiry_fails_a_waiting_task() -> None:
    expired = apply(
        _waiting(),
        _event(4, EventType.APPROVAL_EXPIRED, {"message": "no reviewer in time"}),
    )

    assert expired.status is TaskStatus.FAILED
    assert expired.waiting_approval is False
    assert expired.failure == {
        "code": "APPROVAL_EXPIRED",
        "message": "no reviewer in time",
    }


def test_failure_state_round_trips_through_checkpoint_shape() -> None:
    state = apply(
        _started(),
        _event(3, EventType.TASK_FAILED, {"code": "TOOL_ERROR", "message": "boom"}),
    )
    restored = type(state).from_dict(state.to_dict())

    assert restored == state
    assert state_hash(restored) == state_hash(state)


def test_next_task_status_matches_the_reducer_for_terminal_events() -> None:
    assert next_task_status(TaskStatus.PENDING, EventType.TASK_STARTED) is TaskStatus.RUNNING
    assert next_task_status(TaskStatus.RUNNING, EventType.TASK_SUCCEEDED) is TaskStatus.SUCCEEDED
    assert next_task_status(TaskStatus.RUNNING, EventType.TASK_FAILED) is TaskStatus.FAILED
    assert (
        next_task_status(TaskStatus.WAITING_APPROVAL, EventType.APPROVAL_EXPIRED)
        is TaskStatus.FAILED
    )
    assert next_task_status(TaskStatus.RUNNING, EventType.MODEL_RESULT_COMMITTED) is (
        TaskStatus.RUNNING
    )
    assert (
        next_task_status(TaskStatus.RUNNING, EventType.APPROVAL_REQUESTED)
        is TaskStatus.WAITING_APPROVAL
    )
    assert (
        next_task_status(
            TaskStatus.WAITING_APPROVAL, EventType.APPROVAL_DECIDED, {"approved": True}
        )
        is TaskStatus.RUNNING
    )
    assert (
        next_task_status(
            TaskStatus.WAITING_APPROVAL, EventType.APPROVAL_DECIDED, {"approved": False}
        )
        is TaskStatus.FAILED
    )


def test_terminal_status_cannot_move_again() -> None:
    with pytest.raises(InvalidTransition):
        next_task_status(TaskStatus.SUCCEEDED, EventType.TASK_FAILED)
