"""RBAC-lite matrix, default deny, tenant/ownership and separation of duties."""

import pytest

from aegisloop.application.approvals import ApprovalService
from aegisloop.application.tasks import TaskService
from aegisloop.domain.enums import EventType
from aegisloop.domain.errors import Forbidden
from aegisloop.infrastructure.persistence.governance import (
    InMemoryApprovalStore,
    InMemoryAuditStore,
)
from aegisloop.infrastructure.persistence.in_memory import (
    InMemoryEventStore,
    InMemoryTaskRepository,
)
from aegisloop.security.authz import (
    Authorizer,
    AuthzAction,
    Role,
    parse_role_map,
    parse_tenant_role_map,
)
from aegisloop.security.identity import IdentityContext


def _identity(*roles: Role, user: str = "u1", tenant: str = "t1") -> IdentityContext:
    return IdentityContext(
        subject=f"{tenant}/{user}",
        tenant_id=tenant,
        user_id=user,
        scopes=frozenset(),
        session_id=None,
        policy_version="test",
        roles=frozenset(role.value for role in roles),
    )


MATRIX = {
    Role.OWNER: {
        AuthzAction.TASK_CREATE,
        AuthzAction.TASK_READ,
        AuthzAction.TASK_CANCEL,
        AuthzAction.TOOL_CALL,
        AuthzAction.APPROVAL_DECIDE,
        AuthzAction.AUDIT_READ,
        AuthzAction.ARTIFACT_READ,
    },
    Role.OPERATOR: {
        AuthzAction.TASK_CREATE,
        AuthzAction.TASK_READ,
        AuthzAction.TASK_CANCEL,
        AuthzAction.TOOL_CALL,
        AuthzAction.ARTIFACT_READ,
    },
    Role.APPROVER: {
        AuthzAction.TASK_READ,
        AuthzAction.APPROVAL_DECIDE,
        AuthzAction.AUDIT_READ,
    },
    Role.VIEWER: {AuthzAction.TASK_READ, AuthzAction.ARTIFACT_READ},
    Role.AUDITOR: {
        AuthzAction.TASK_READ,
        AuthzAction.AUDIT_READ,
        AuthzAction.ARTIFACT_READ,
    },
}


@pytest.mark.parametrize("role,allowed", MATRIX.items())
@pytest.mark.parametrize("action", list(AuthzAction))
def test_matrix(role, allowed, action) -> None:
    decision = Authorizer().authorize(
        _identity(role),
        action,
        resource={"tenant_id": "t1", "user_id": "u1", "creator_id": "creator"},
    )
    assert decision.allowed is (action in allowed), decision.reason_code


def test_no_roles_is_default_deny() -> None:
    decision = Authorizer().authorize(_identity(), AuthzAction.TASK_READ)
    assert not decision.allowed
    assert decision.reason_code == "no_role"


def test_cross_tenant_is_denied() -> None:
    decision = Authorizer().authorize(
        _identity(Role.OWNER),
        AuthzAction.TASK_READ,
        resource={"tenant_id": "t2", "user_id": "u1"},
    )
    assert not decision.allowed
    assert decision.reason_code == "tenant_mismatch"


def test_writer_cannot_read_someone_elses_task() -> None:
    decision = Authorizer().authorize(
        _identity(Role.OPERATOR),
        AuthzAction.TASK_READ,
        resource={"tenant_id": "t1", "user_id": "u2"},
    )
    assert not decision.allowed
    assert decision.reason_code == "not_resource_owner"


def test_auditor_can_read_across_the_tenant() -> None:
    decision = Authorizer().authorize(
        _identity(Role.AUDITOR),
        AuthzAction.TASK_READ,
        resource={"tenant_id": "t1", "user_id": "u2"},
    )
    assert decision.allowed


def test_creator_cannot_approve_their_own_task() -> None:
    decision = Authorizer().authorize(
        _identity(Role.APPROVER),
        AuthzAction.APPROVAL_DECIDE,
        resource={"tenant_id": "t1", "user_id": "u1", "creator_id": "u1"},
    )
    assert not decision.allowed
    assert decision.reason_code == "separation_of_duties"


def test_shadow_never_blocks() -> None:
    decision = Authorizer("shadow").authorize(_identity(), AuthzAction.TASK_CREATE)
    assert decision.allowed and decision.shadow


def test_role_map_parses_and_rejects_bad_input() -> None:
    mapping = parse_role_map('{"local-dev-subject": ["owner"]}')
    assert mapping["local-dev-subject"] == frozenset({Role.OWNER})
    with pytest.raises(ValueError):
        parse_role_map("not-json")
    with pytest.raises(ValueError):
        parse_role_map('{"x": ["root"]}')


async def test_viewer_cannot_create_at_the_service_boundary() -> None:
    audit = InMemoryAuditStore()
    service = TaskService(
        InMemoryTaskRepository(),
        InMemoryEventStore(),
        authorizer=Authorizer(),
        audit_store=audit,
    )
    with pytest.raises(Forbidden, match="AUTHZ_DENIED"):
        await service.create_task(
            _identity(Role.VIEWER),
            goal="read only",
            client_request_id="viewer-create",
            harness_version="h1-basic-v1",
            model_config={"provider": "fake"},
            budget={"max_tokens": 10},
        )
    entry = (await audit.list_for("t1", "u1", limit=10))[0]
    assert entry.decision == "deny"
    assert entry.reason == "action_not_permitted"
    assert entry.action == "task:create"


async def test_operator_can_create_at_the_service_boundary() -> None:
    service = TaskService(
        InMemoryTaskRepository(),
        InMemoryEventStore(),
        authorizer=Authorizer(),
    )
    task = await service.create_task(
        _identity(Role.OPERATOR),
        goal="operator create",
        client_request_id="operator-create",
        harness_version="h1-basic-v1",
        model_config={"provider": "fake"},
        budget={"max_tokens": 10},
    )
    assert task.user_id == "u1"


async def test_viewer_cannot_decide_an_approval() -> None:
    audit = InMemoryAuditStore()
    service = ApprovalService(InMemoryApprovalStore(), audit, authorizer=Authorizer())
    owner = _identity(Role.OWNER)
    approval = await service.request_for_task(
        owner,
        task_id="task-approval",
        tenant_id="t1",
        user_id="u1",
        action="write_report",
        required_scope="reports:write",
        trace_id="trace-approval",
    )
    viewer = IdentityContext(
        subject="t1/u1",
        tenant_id="t1",
        user_id="u1",
        scopes=frozenset({"approvals:decide"}),
        session_id=None,
        policy_version="test",
        roles=frozenset({Role.VIEWER.value}),
    )
    with pytest.raises(Forbidden, match="AUTHZ_DENIED"):
        await service.decide(viewer, approval.id, approve=True, trace_id="trace-approval")
    entries = await audit.list_for_tenant("t1", limit=20)
    assert any(entry.action == "approval:decide" and entry.decision == "deny" for entry in entries)


def test_role_inheritance_is_explicit_and_effective() -> None:
    operator = _identity(Role.OPERATOR)
    effective = Authorizer().effective_roles(operator)
    assert effective == frozenset({Role.OPERATOR, Role.VIEWER})
    owner = Authorizer().effective_roles(_identity(Role.OWNER))
    assert owner == frozenset(Role)


def test_tenant_role_map_grants_only_the_named_tenant() -> None:
    authorizer = Authorizer(tenant_role_map=parse_tenant_role_map('{"t1": {"u1": ["operator"]}}'))
    granted = authorizer.authorize(
        _identity(user="u1", tenant="t1"),
        AuthzAction.TASK_CREATE,
        resource={"tenant_id": "t1", "user_id": "u1"},
    )
    denied = authorizer.authorize(
        _identity(user="u1", tenant="t2"),
        AuthzAction.TASK_CREATE,
        resource={"tenant_id": "t2", "user_id": "u1"},
    )
    assert granted.allowed
    assert not denied.allowed
    with pytest.raises(ValueError):
        parse_tenant_role_map('{"t1": ["owner"]}')


async def test_shadow_allows_the_request_but_audits_the_policy_denial() -> None:
    audit = InMemoryAuditStore()
    events = InMemoryEventStore()
    service = TaskService(
        InMemoryTaskRepository(),
        events,
        authorizer=Authorizer("shadow"),
        audit_store=audit,
    )
    task = await service.create_task(
        _identity(Role.VIEWER),
        goal="shadow create",
        client_request_id="shadow-create",
        harness_version="h1-basic-v1",
        model_config={"provider": "fake"},
        budget={"max_tokens": 10},
    )
    entry = (await audit.list_for("t1", "u1", limit=10))[0]
    assert entry.decision == "deny"
    assert entry.reason == "action_not_permitted"
    rows = [event async for event in events.stream_after(task.id)]
    decision = next(row for row in rows if row.event_type is EventType.AUTHZ_DECISION)
    assert decision.payload["decision"] == "deny"
    assert decision.payload["effective_allowed"] is True
    assert decision.payload["shadow"] is True


async def test_task_create_and_cancel_emit_authz_decision_events() -> None:
    events = InMemoryEventStore()
    service = TaskService(InMemoryTaskRepository(), events, authorizer=Authorizer())
    task = await service.create_task(
        _identity(Role.OWNER),
        goal="evented create",
        client_request_id="evented-create",
        harness_version="h1-basic-v1",
        model_config={"provider": "fake"},
        budget={"max_tokens": 10},
    )
    created = [event async for event in events.stream_after(task.id)]
    assert [row.event_type for row in created] == [
        EventType.TASK_CREATED,
        EventType.AUTHZ_DECISION,
    ]
    assert created[1].payload["action"] == "task:create"
    assert created[1].payload["decision"] == "allow"

    await service.cancel_task(_identity(Role.OWNER), task.id)
    rows = [event async for event in events.stream_after(task.id)]
    assert [row.event_type for row in rows][-2:] == [
        EventType.AUTHZ_DECISION,
        EventType.TASK_CANCELED,
    ]
    assert rows[-2].payload["action"] == "task:cancel"


async def test_denied_cancel_is_recorded_before_the_403() -> None:
    events = InMemoryEventStore()
    service = TaskService(InMemoryTaskRepository(), events, authorizer=Authorizer())
    task = await service.create_task(
        _identity(Role.OWNER),
        goal="deny cancel",
        client_request_id="deny-cancel",
        harness_version="h1-basic-v1",
        model_config={"provider": "fake"},
        budget={"max_tokens": 10},
    )
    with pytest.raises(Forbidden, match="AUTHZ_DENIED"):
        await service.cancel_task(_identity(user="u1", tenant="t1"), task.id)
    rows = [event async for event in events.stream_after(task.id)]
    assert rows[-1].event_type is EventType.AUTHZ_DECISION
    assert rows[-1].payload["decision"] == "deny"
    assert rows[-1].payload["reason"] == "no_role"


@pytest.mark.parametrize(
    "field",
    ["authz_role_map", "authz_tenant_role_map", "authz_group_role_map"],
)
def test_invalid_authz_maps_fail_at_startup(field: str) -> None:
    from aegisloop.core.config import Settings

    with pytest.raises(ValueError):
        Settings(**{field: '{"broken": ["not-a-role"]}'})
