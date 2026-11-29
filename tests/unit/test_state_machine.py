import pytest

from aegisloop.domain.enums import TaskStatus
from aegisloop.domain.errors import InvalidTransition
from aegisloop.domain.state_machine import ensure_task_transition


def test_pending_can_start_or_cancel() -> None:
    ensure_task_transition(TaskStatus.PENDING, TaskStatus.RUNNING)
    ensure_task_transition(TaskStatus.PENDING, TaskStatus.CANCELED)


def test_waiting_approval_can_resume() -> None:
    ensure_task_transition(TaskStatus.WAITING_APPROVAL, TaskStatus.RUNNING)


@pytest.mark.parametrize("terminal", [TaskStatus.SUCCEEDED, TaskStatus.FAILED, TaskStatus.CANCELED])
def test_terminal_tasks_cannot_restart(terminal: TaskStatus) -> None:
    with pytest.raises(InvalidTransition):
        ensure_task_transition(terminal, TaskStatus.RUNNING)
