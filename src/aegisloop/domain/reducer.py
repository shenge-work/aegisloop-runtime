"""Deterministic task reducer.

State is a pure function of committed events: same events in, same state out. No
wall clock, no randomness, no model calls. Replay must therefore be reproducible
across processes and machines.
"""

import hashlib
import json
from dataclasses import asdict, dataclass, field, replace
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
    tenant_id: str = ""
    user_id: str = ""
    trace_id: str = ""
    scopes: tuple[str, ...] = ()
    goal: str = ""
    harness_version: str = ""
    status: TaskStatus = TaskStatus.PENDING
    last_event_seq: int = 0
    model_calls: int = 0
    tool_calls: int = 0
    steps: tuple[StepRecord, ...] = ()
    artifact_refs: tuple[str, ...] = ()
    selected_skills: tuple[dict[str, Any], ...] = ()
    waiting_approval: bool = False
    pending_action: dict[str, Any] | None = None
    approved_action: dict[str, Any] | None = None
    failure: dict[str, Any] | None = None
    budget: dict[str, int] = field(default_factory=dict)
    tokens_used: int = 0
    cost_micros: int = 0
    tool_calls_used: int = 0

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["status"] = self.status.value
        data["steps"] = [asdict(step) for step in self.steps]
        data["artifact_refs"] = list(self.artifact_refs)
        data["selected_skills"] = [dict(item) for item in self.selected_skills]
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TaskState":
        return cls(
            task_id=data["task_id"],
            tenant_id=data.get("tenant_id", ""),
            user_id=data.get("user_id", ""),
            trace_id=data.get("trace_id", ""),
            scopes=tuple(data.get("scopes") or ()),
            goal=data["goal"],
            harness_version=data["harness_version"],
            status=TaskStatus(data["status"]),
            last_event_seq=data["last_event_seq"],
            model_calls=data["model_calls"],
            tool_calls=data["tool_calls"],
            steps=tuple(StepRecord(**step) for step in data["steps"]),
            artifact_refs=tuple(data["artifact_refs"]),
            selected_skills=tuple(dict(item) for item in data.get("selected_skills") or ()),
            waiting_approval=data["waiting_approval"],
            failure=data.get("failure"),
            budget=dict(data.get("budget") or {}),
            tokens_used=int(data.get("tokens_used", 0)),
            cost_micros=int(data.get("cost_micros", 0)),
            tool_calls_used=int(data.get("tool_calls_used", data["tool_calls"])),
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
            tenant_id=payload.get("tenant_id", state.tenant_id),
            user_id=payload.get("user_id", state.user_id),
            trace_id=payload.get("trace_id", state.trace_id),
            scopes=tuple(payload.get("scopes") or state.scopes),
            goal=payload.get("goal", state.goal),
            harness_version=payload.get("harness_version", state.harness_version),
            budget=dict(payload.get("budget") or state.budget),
            status=TaskStatus.PENDING,
        )

    if event.event_type == EventType.TASK_STARTED:
        return replace(base, status=TaskStatus.RUNNING)

    if event.event_type == EventType.TASK_CANCEL_REQUESTED:
        return replace(base, status=TaskStatus.CANCELING)

    if event.event_type == EventType.TASK_CANCELED:
        return replace(base, status=TaskStatus.CANCELED)

    if event.event_type == EventType.TASK_SUCCEEDED:
        return replace(base, status=TaskStatus.SUCCEEDED, failure=None)

    if event.event_type == EventType.TASK_FAILED:
        failure = payload.get("failure")
        if not isinstance(failure, dict):
            failure = {
                "code": payload.get("code", "TASK_FAILED"),
                "message": payload.get("message", ""),
            }
        return replace(
            base,
            status=TaskStatus.FAILED,
            waiting_approval=False,
            pending_action=None,
            approved_action=None,
            failure=failure,
        )

    if event.event_type == EventType.APPROVAL_EXPIRED:
        return replace(
            base,
            status=TaskStatus.FAILED,
            waiting_approval=False,
            pending_action=None,
            approved_action=None,
            failure={
                "code": "APPROVAL_EXPIRED",
                "message": payload.get("message", "approval expired before a decision"),
            },
        )

    if event.event_type == EventType.MODEL_RESULT_COMMITTED:
        tokens, cost = _usage_delta(payload)
        return replace(
            base,
            model_calls=state.model_calls + 1,
            tokens_used=state.tokens_used + tokens,
            cost_micros=state.cost_micros + cost,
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
            approved_action=None,
            tool_calls_used=state.tool_calls_used + 1,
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

    if event.event_type == EventType.SKILL_SELECTED:
        return replace(
            base,
            selected_skills=state.selected_skills + (dict(payload),),
        )

    if event.event_type == EventType.APPROVAL_REQUESTED:
        return replace(
            base,
            status=TaskStatus.WAITING_APPROVAL,
            waiting_approval=True,
            pending_action=dict(payload),
        )

    if event.event_type == EventType.APPROVAL_DECIDED:
        approved = bool(payload.get("approved"))
        pending = state.pending_action or {}
        decided_id = str(payload.get("approval_id") or "")
        if approved and decided_id and decided_id != str(pending.get("approval_id") or ""):
            # A decision for another approval must not unlock this call.
            return replace(
                base,
                status=TaskStatus.FAILED,
                waiting_approval=False,
                pending_action=None,
                approved_action=None,
                failure={
                    "code": "APPROVAL_MISMATCH",
                    "message": "decision does not match the pending approval",
                },
            )
        if approved:
            return replace(
                base,
                status=TaskStatus.RUNNING,
                waiting_approval=False,
                pending_action=None,
                approved_action=dict(pending) if pending else None,
            )
        return replace(
            base,
            status=TaskStatus.FAILED,
            waiting_approval=False,
            pending_action=None,
            approved_action=None,
            failure={"code": "APPROVAL_REJECTED", "message": payload.get("message", "")},
        )

    if event.event_type in (
        EventType.CHECKPOINT_WRITTEN,
        EventType.PROMPT_RENDERED,
        EventType.MEMORY_RECALLED,
        EventType.AUTHZ_DECISION,
        EventType.DELIVERY_ATTEMPTED,
        EventType.DELIVERY_FAILED,
        EventType.PLAN_PROPOSED,
        EventType.PLAN_APPROVED,
        EventType.PLAN_REJECTED,
    ):
        # Position advances, semantic state does not. PROMPT_RENDERED records an
        # attempted input, AUTHZ_DECISION records an access decision; neither is a
        # completed step.
        return base

    raise ReducerError(f"Unsupported event type {event.event_type} at seq {event.event_seq}")


def _usage_delta(payload: dict[str, Any]) -> tuple[int, int]:
    usage = payload.get("usage")
    if not isinstance(usage, dict):
        return 0, 0
    total = usage.get("total_tokens")
    if total is None:
        total = _as_int(usage.get("input_tokens")) + _as_int(usage.get("output_tokens"))
    if total == 0:
        total = _as_int(usage.get("prompt_tokens")) + _as_int(usage.get("completion_tokens"))
    return total, _as_int(usage.get("cost_micros"))


def _as_int(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def state_hash(state: TaskState) -> str:
    # last_event_seq is a stream position, not semantic progress. Excluding it keeps
    # the hash stable across bookkeeping-only events such as PROMPT_RENDERED; the
    # checkpoint record binds the position separately.
    data = state.to_dict()
    data.pop("last_event_seq", None)
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
