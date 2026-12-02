"""Deterministic task reducer.

State is a pure function of committed events: same events in, same state out. No
wall clock, no randomness, no model calls. Replay must therefore be reproducible
across processes and machines.
"""

import hashlib
import json
from dataclasses import asdict, dataclass, replace
from typing import Any

from aegisloop.domain.enums import EventType, TaskStatus
from aegisloop.domain.models import TaskEvent


class ReducerError(ValueError):
    """Raised when an event stream cannot be reduced deterministically."""


@dataclass(frozen=True, slots=True)
class StepRecord:
    event_seq: int
    kind: str
    output_ref: str | None = None
    digest: str | None = None


@dataclass(frozen=True, slots=True)
class TaskState:
    task_id: str = ""
    goal: str = ""
    harness_version: str = ""
    status: TaskStatus = TaskStatus.PENDING
    last_event_seq: int = 0
    model_calls: int = 0
    tool_calls: int = 0
    steps: tuple[StepRecord, ...] = ()
    artifact_refs: tuple[str, ...] = ()
    waiting_approval: bool = False

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["status"] = self.status.value
        data["steps"] = [asdict(step) for step in self.steps]
        data["artifact_refs"] = list(self.artifact_refs)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TaskState":
        return cls(
            task_id=data["task_id"],
            goal=data["goal"],
            harness_version=data["harness_version"],
            status=TaskStatus(data["status"]),
            last_event_seq=data["last_event_seq"],
            model_calls=data["model_calls"],
            tool_calls=data["tool_calls"],
            steps=tuple(StepRecord(**step) for step in data["steps"]),
            artifact_refs=tuple(data["artifact_refs"]),
            waiting_approval=data["waiting_approval"],
        )


def empty_state(task_id: str) -> TaskState:
    return TaskState(task_id=task_id)


def apply(state: TaskState, event: TaskEvent) -> TaskState:
    """Apply one event. Non-contiguous sequences are a hard error, never a gap."""
    if event.task_id != state.task_id:
        raise ReducerError(f"Event for {event.task_id} cannot be applied to {state.task_id}")
    if event.event_seq != state.last_event_seq + 1:
        raise ReducerError(f"Expected event_seq {state.last_event_seq + 1}, got {event.event_seq}")

    base = replace(state, last_event_seq=event.event_seq)
    payload = event.payload

    if event.event_type == EventType.TASK_CREATED:
        return replace(
            base,
            goal=payload.get("goal", state.goal),
            harness_version=payload.get("harness_version", state.harness_version),
            status=TaskStatus.PENDING,
        )

    if event.event_type == EventType.TASK_STARTED:
        return replace(base, status=TaskStatus.RUNNING)

    if event.event_type == EventType.TASK_CANCEL_REQUESTED:
        return replace(base, status=TaskStatus.CANCELING)

    if event.event_type == EventType.TASK_CANCELED:
        return replace(base, status=TaskStatus.CANCELED)

    if event.event_type == EventType.MODEL_RESULT_COMMITTED:
        return replace(
            base,
            model_calls=state.model_calls + 1,
            steps=state.steps
            + (
                StepRecord(
                    event_seq=event.event_seq,
                    kind="model",
                    output_ref=payload.get("artifact_uri"),
                    digest=payload.get("sha256"),
                ),
            ),
            artifact_refs=(
                state.artifact_refs + (payload["artifact_uri"],)
                if payload.get("artifact_uri")
                else state.artifact_refs
            ),
        )

    if event.event_type == EventType.TOOL_RESULT_COMMITTED:
        return replace(
            base,
            tool_calls=state.tool_calls + 1,
            steps=state.steps
            + (
                StepRecord(
                    event_seq=event.event_seq,
                    kind="tool",
                    output_ref=payload.get("artifact_uri"),
                    digest=payload.get("sha256"),
                ),
            ),
        )

    if event.event_type == EventType.APPROVAL_DECIDED:
        return replace(base, waiting_approval=False)

    if event.event_type == EventType.CHECKPOINT_WRITTEN:
        return base

    raise ReducerError(f"Unsupported event type {event.event_type} at seq {event.event_seq}")


def state_hash(state: TaskState) -> str:
    canonical = json.dumps(state.to_dict(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
