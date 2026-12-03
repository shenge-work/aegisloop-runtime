"""Plan approval: propose, separate approver, dispatch, reject, expire."""

from datetime import timedelta

import pytest

from aegisloop.application.plans import PlanService
from aegisloop.application.tasks import TaskService
from aegisloop.domain.approval import ApprovalRejected
from aegisloop.domain.models import utc_now
from aegisloop.domain.plan import PlanStatus
from aegisloop.infrastructure.persistence.governance import InMemoryAuditStore
from aegisloop.infrastructure.persistence.in_memory import (
    InMemoryAttemptQueue,
    InMemoryEventStore,
    InMemoryTaskRepository,
)
from aegisloop.infrastructure.persistence.plans import InMemoryPlanStore
from aegisloop.security.identity import IdentityContext


def _creator(**changes) -> IdentityContext:
    values = dict(
        subject="creator",
        tenant_id="tenant-a",
        user_id="user-a",
        scopes=frozenset({"tasks:write", "plans:write"}),
        session_id=None,
        policy_version="v1",
        roles=frozenset({"owner"}),
    )
    values.update(changes)
    return IdentityContext(**values)


def _approver() -> IdentityContext:
    return IdentityContext(
        "approver",
        "tenant-a",
        "user-b",
        frozenset({"approvals:decide"}),
        None,
        "v1",
        frozenset({"approver"}),
    )


def _service(
    ttl: int = 900,
) -> tuple[PlanService, InMemoryPlanStore, InMemoryTaskRepository, InMemoryAuditStore]:
    tasks_repo = InMemoryTaskRepository()
    events = InMemoryEventStore()
    tasks = TaskService(tasks_repo, events, attempts=InMemoryAttemptQueue())
    store = InMemoryPlanStore()
    audit = InMemoryAuditStore()
    return PlanService(store, tasks, audit=audit, ttl_seconds=ttl), store, tasks_repo, audit


async def test_approval_dispatches_one_task_with_the_plan_steps() -> None:
    service, store, tasks, audit = _service()
    plan = await service.propose(
        _creator(),
        goal="prepare the release",
        steps=[{"title": "collect evidence"}, {"title": "write the report"}],
    )
    assert plan.status is PlanStatus.PENDING
    assert [event["event_type"] for event in await store.events(plan.id)] == ["PLAN_PROPOSED"]

    with pytest.raises(ApprovalRejected):
        await service.decide(
            _creator(scopes=frozenset({"tasks:write", "plans:write", "approvals:decide"})),
            plan.id,
            approve=True,
        )

    decided = await service.decide(_approver(), plan.id, approve=True)
    assert decided.status is PlanStatus.DISPATCHED
    assert decided.task_id is not None
    task = await tasks.get(decided.task_id)
    assert task is not None
    assert "collect evidence" in task.goal and "write the report" in task.goal
    assert [event["event_type"] for event in await store.events(plan.id)] == [
        "PLAN_PROPOSED",
        "PLAN_APPROVED",
    ]
    verification = await audit.verify_chain("tenant-a")
    assert verification.ok


async def test_rejection_is_terminal_and_does_not_dispatch() -> None:
    service, store, tasks, _audit = _service()
    plan = await service.propose(_creator(), goal="risky plan", steps=[{"title": "do it"}])
    rejected = await service.decide(_approver(), plan.id, approve=False, message="not this quarter")
    assert rejected.status is PlanStatus.REJECTED
    assert rejected.rejection_reason == "not this quarter"
    assert rejected.task_id is None
    assert await tasks.get(plan.id) is None
    assert [event["event_type"] for event in await store.events(plan.id)] == [
        "PLAN_PROPOSED",
        "PLAN_REJECTED",
    ]


async def test_expired_plan_is_rejected_by_the_sweeper() -> None:
    service, store, _tasks, audit = _service(ttl=1)
    plan = await service.propose(_creator(), goal="too slow", steps=[{"title": "wait"}])
    assert await service.sweep(now=utc_now() + timedelta(seconds=2)) == 1
    updated = await store.get(plan.id)
    assert updated is not None and updated.status is PlanStatus.EXPIRED
    assert [event["event_type"] for event in await store.events(plan.id)] == [
        "PLAN_PROPOSED",
        "PLAN_REJECTED",
    ]
    assert (await audit.verify_chain("tenant-a")).ok


async def test_list_plans_scopes_by_role() -> None:
    service, _store, _tasks, _audit = _service()
    own = await service.propose(_creator(), goal="own plan", steps=[{"title": "one"}])
    other = await service.propose(
        _creator(user_id="user-c", subject="other"), goal="other plan", steps=[{"title": "two"}]
    )

    assert [plan.id for plan in await service.list_plans(_creator())] == [own.id]
    assert {plan.id for plan in await service.list_plans(_approver())} == {own.id, other.id}
