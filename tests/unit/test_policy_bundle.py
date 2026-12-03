"""Risk grading: admission and approval are separate decisions."""

from aegisloop.domain.enums import EventType, TaskStatus
from aegisloop.domain.models import TaskEvent
from aegisloop.domain.reducer import apply, empty_state
from aegisloop.harness.context import ContextBuilder, ToolBinding
from aegisloop.security.identity import IdentityContext
from aegisloop.security.policy import (
    DecisionKind,
    DefaultPolicyEngine,
    PolicyBundle,
    RiskLevel,
)


def _identity(*scopes: str) -> IdentityContext:
    return IdentityContext(
        subject="tenant-a/user-a",
        tenant_id="tenant-a",
        user_id="user-a",
        scopes=frozenset(scopes),
        session_id=None,
        policy_version="test",
    )


def _resource(scope: str = "tools:call") -> dict:
    return {"required_scope": scope, "tenant_id": "tenant-a", "user_id": "user-a"}


def test_a_low_risk_tool_is_allowed_without_an_approval() -> None:
    engine = DefaultPolicyEngine(PolicyBundle(version="v1"))
    decision = engine.assess(
        _identity("tools:call"), "tools:call", _resource(), tool_name="runtime.echo"
    )
    assert decision.kind is DecisionKind.ALLOW
    assert decision.risk is RiskLevel.LOW
    assert decision.policy_version == "v1"


def test_a_high_risk_tool_parks_for_approval() -> None:
    engine = DefaultPolicyEngine(PolicyBundle(version="v1", approval_threshold=RiskLevel.HIGH))
    decision = engine.assess(
        _identity("tools:call"),
        "tools:call",
        _resource(),
        tool_name="fs.write",
        declared_risk="high",
    )
    assert decision.kind is DecisionKind.APPROVE
    assert decision.risk is RiskLevel.HIGH


def test_the_bundle_can_lower_or_deny_a_tool() -> None:
    bundle = PolicyBundle(
        version="v2",
        approval_threshold=RiskLevel.HIGH,
        overrides={"fs.read": RiskLevel.LOW},
        denied=frozenset({"shell.exec"}),
    )
    engine = DefaultPolicyEngine(bundle)
    read = engine.assess(
        _identity("tools:call"),
        "tools:call",
        _resource(),
        tool_name="fs.read",
        declared_risk="high",
    )
    assert read.kind is DecisionKind.ALLOW
    exec_decision = engine.assess(
        _identity("tools:call"), "tools:call", _resource(), tool_name="shell.exec"
    )
    assert exec_decision.kind is DecisionKind.DENY


def test_a_medium_threshold_parks_medium_risk() -> None:
    engine = DefaultPolicyEngine(PolicyBundle(version="v3", approval_threshold=RiskLevel.MEDIUM))
    decision = engine.assess(
        _identity("tools:call"),
        "tools:call",
        _resource(),
        tool_name="http.post",
        declared_risk="medium",
    )
    assert decision.kind is DecisionKind.APPROVE


def test_missing_scope_denies_before_grading() -> None:
    engine = DefaultPolicyEngine(PolicyBundle(version="v4", denied=frozenset()))
    decision = engine.assess(_identity(), "tools:call", _resource(), tool_name="runtime.echo")
    assert decision.kind is DecisionKind.DENY
    assert "scope" in decision.reason


def test_prompt_marks_high_risk_tools_as_requiring_approval() -> None:
    request = ContextBuilder(max_chars=2_000).build(
        state=empty_state("task-1"),
        tools=[ToolBinding("fs", "write", "Write a file", {"type": "object"}, "1", risk="high")],
        transcript=[],
    )
    assert request["tools"][0]["requires_approval"] is True
    assert request["tools"][0]["risk"] == "high"


def _event(seq: int, event_type: EventType, payload: dict) -> TaskEvent:
    return TaskEvent(task_id="task-1", event_seq=seq, event_type=event_type, payload=payload)


def test_approval_request_parks_the_task_with_the_exact_action() -> None:
    state = empty_state("task-1")
    state = apply(state, _event(1, EventType.TASK_CREATED, {"goal": "g", "harness_version": "h1"}))
    state = apply(state, _event(2, EventType.TASK_STARTED, {}))
    state = apply(
        state,
        _event(
            3,
            EventType.APPROVAL_REQUESTED,
            {"approval_id": "ap-1", "tool": "fs.write", "arguments": {"path": "a"}, "step_seq": 1},
        ),
    )
    assert state.status is TaskStatus.WAITING_APPROVAL
    assert state.pending_action["approval_id"] == "ap-1"

    state = apply(
        state, _event(4, EventType.APPROVAL_DECIDED, {"approval_id": "ap-1", "approved": True})
    )
    assert state.status is TaskStatus.RUNNING
    assert state.pending_action is None
    assert state.approved_action["tool"] == "fs.write"

    state = apply(
        state,
        _event(5, EventType.TOOL_RESULT_COMMITTED, {"inline": {"tool": "fs.write", "result": {}}}),
    )
    assert state.approved_action is None


def test_a_decision_for_another_approval_cannot_unlock_the_call() -> None:
    state = empty_state("task-1")
    state = apply(state, _event(1, EventType.TASK_CREATED, {"goal": "g", "harness_version": "h1"}))
    state = apply(
        state,
        _event(
            2,
            EventType.APPROVAL_REQUESTED,
            {"approval_id": "ap-1", "tool": "fs.write", "arguments": {}},
        ),
    )
    state = apply(
        state, _event(3, EventType.APPROVAL_DECIDED, {"approval_id": "ap-2", "approved": True})
    )
    assert state.status is TaskStatus.FAILED
    assert state.failure["code"] == "APPROVAL_MISMATCH"


def test_rejection_fails_the_task_and_clears_the_action() -> None:
    state = empty_state("task-1")
    state = apply(state, _event(1, EventType.TASK_CREATED, {"goal": "g", "harness_version": "h1"}))
    state = apply(
        state,
        _event(
            2,
            EventType.APPROVAL_REQUESTED,
            {"approval_id": "ap-1", "tool": "fs.write", "arguments": {}},
        ),
    )
    state = apply(
        state,
        _event(
            3,
            EventType.APPROVAL_DECIDED,
            {"approval_id": "ap-1", "approved": False, "message": "no"},
        ),
    )
    assert state.status is TaskStatus.FAILED
    assert state.failure["code"] == "APPROVAL_REJECTED"
    assert state.pending_action is None
    assert state.approved_action is None
