from aegisloop.domain.enums import EventType, TaskStatus
from aegisloop.domain.errors import InvalidTransition

TASK_TRANSITIONS: dict[TaskStatus, frozenset[TaskStatus]] = {
    TaskStatus.PENDING: frozenset(
        {TaskStatus.RUNNING, TaskStatus.CANCELING, TaskStatus.CANCELED, TaskStatus.FAILED}
    ),
    TaskStatus.RUNNING: frozenset(
        {
            TaskStatus.WAITING_APPROVAL,
            TaskStatus.CANCELING,
            TaskStatus.SUCCEEDED,
            TaskStatus.FAILED,
        }
    ),
    TaskStatus.WAITING_APPROVAL: frozenset(
        {TaskStatus.RUNNING, TaskStatus.CANCELING, TaskStatus.FAILED}
    ),
    TaskStatus.CANCELING: frozenset({TaskStatus.CANCELED}),
    TaskStatus.SUCCEEDED: frozenset(),
    TaskStatus.FAILED: frozenset(),
    TaskStatus.CANCELED: frozenset(),
}

_TARGET_BY_EVENT: dict[EventType, TaskStatus] = {
    EventType.TASK_CREATED: TaskStatus.PENDING,
    EventType.TASK_STARTED: TaskStatus.RUNNING,
    EventType.TASK_CANCEL_REQUESTED: TaskStatus.CANCELING,
    EventType.TASK_CANCELED: TaskStatus.CANCELED,
    EventType.TASK_SUCCEEDED: TaskStatus.SUCCEEDED,
    EventType.TASK_FAILED: TaskStatus.FAILED,
    EventType.APPROVAL_REQUESTED: TaskStatus.WAITING_APPROVAL,
    EventType.APPROVAL_EXPIRED: TaskStatus.FAILED,
}


def ensure_task_transition(current: TaskStatus, target: TaskStatus) -> None:
    if target not in TASK_TRANSITIONS[current]:
        raise InvalidTransition(f"Task transition {current} -> {target} is not allowed")


def next_task_status(
    current: TaskStatus,
    event_type: EventType,
    payload: dict | None = None,
) -> TaskStatus:
    """Status a task row should project after one committed event.

    Events that only describe work (model/tool/checkpoint) do not move the task.
    An approval decision returns the task to RUNNING when approved, otherwise FAILED.
    """
    if event_type is EventType.APPROVAL_DECIDED:
        approved = bool((payload or {}).get("approved"))
        target = TaskStatus.RUNNING if approved else TaskStatus.FAILED
    else:
        target = _TARGET_BY_EVENT.get(event_type)

    if target is None or target == current:
        return current
    ensure_task_transition(current, target)
    return target
