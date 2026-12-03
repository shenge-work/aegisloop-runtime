"""TaskService: control-plane commands over a transactional unit of work."""

from collections.abc import Callable
from datetime import datetime

from aegisloop.application.ports import (
    AttemptStore,
    AuditStore,
    EventStore,
    OutboxStore,
    TaskRepository,
    UnitOfWork,
)
from aegisloop.application.tenancy import QuotaService
from aegisloop.domain.audit import AuditEntry
from aegisloop.domain.enums import EventType, TaskStatus
from aegisloop.domain.errors import Forbidden, InvalidTransition, QueueSaturated, ResourceNotFound
from aegisloop.domain.models import Task, TaskEvent, utc_now
from aegisloop.domain.state_machine import ensure_task_transition
from aegisloop.security.authz import Authorizer, AuthzAction, AuthzDecision
from aegisloop.security.identity import IdentityContext


class NullUnitOfWork:
    """Development boundary: no database transaction, keeps adapters pluggable."""

    def __init__(
        self,
        tasks: TaskRepository,
        events: EventStore,
        outbox: OutboxStore | None = None,
        attempts: AttemptStore | None = None,
    ) -> None:
        self.tasks = tasks
        self.events = events
        self.outbox = outbox
        self.attempts = attempts

    async def __aenter__(self) -> UnitOfWork:
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> bool:
        return False


def _validate_budget(budget: dict[str, int]) -> None:
    for key, value in budget.items():
        if not isinstance(key, str) or not isinstance(value, int) or isinstance(value, bool):
            raise ValueError(f"budget {key!r} must be a non-negative integer")
        if value < 0:
            raise ValueError(f"budget {key!r} must be a non-negative integer")


class TaskService:
    def __init__(
        self,
        tasks: TaskRepository | None = None,
        events: EventStore | None = None,
        unit_of_work: Callable[[], UnitOfWork] | None = None,
        attempts: AttemptStore | None = None,
        quota: QuotaService | None = None,
        max_inflight: int = 0,
        authorizer: Authorizer | None = None,
        audit_store: AuditStore | None = None,
    ) -> None:
        if unit_of_work is None:
            if tasks is None or events is None:
                raise ValueError("Provide either tasks and events, or a unit_of_work factory")
            unit_of_work = lambda: NullUnitOfWork(  # noqa: E731
                tasks, events, attempts=attempts
            )
        self._uow = unit_of_work
        self._attempts = attempts
        self._quota = quota
        self._max_inflight = max(0, max_inflight)
        self._authorizer = authorizer
        self._audit = audit_store

    async def _authorize(
        self, identity: IdentityContext, action: AuthzAction, resource: dict | None = None
    ) -> AuthzDecision | None:
        if self._authorizer is None:
            return None
        decision = self._authorizer.authorize(identity, action, resource=resource)
        if self._audit is not None:
            resource_type = action.value.split(":", 1)[0]
            await self._audit.append(
                AuditEntry(
                    tenant_id=identity.tenant_id,
                    user_id=identity.user_id,
                    actor_subject=identity.subject,
                    action=action.value,
                    resource_type=resource_type,
                    resource_id=str((resource or {}).get("id") or ""),
                    decision=decision.audit_decision,
                    policy_version=decision.policy_version,
                    trace_id=str(getattr(identity, "trace_id", "")),
                    reason=decision.audit_reason,
                )
            )
        return decision

    def _authz_payload(
        self,
        identity: IdentityContext,
        action: AuthzAction,
        decision: AuthzDecision | None,
        resource: dict | None,
    ) -> dict:
        if decision is None:
            return {}
        effective = ()
        if self._authorizer is not None:
            effective = tuple(
                sorted(role.value for role in self._authorizer.effective_roles(identity))
            )
        return {
            "action": action.value,
            "decision": decision.audit_decision,
            "effective_allowed": decision.allowed,
            "policy_allowed": decision.policy_allowed,
            "shadow": decision.shadow,
            "reason": decision.audit_reason,
            "policy_version": decision.policy_version,
            "roles": sorted(identity.roles),
            "effective_roles": list(effective),
            "resource_id": str((resource or {}).get("id") or ""),
            "trace_id": str(getattr(identity, "trace_id", "")),
        }

    async def _append_authz_event(
        self,
        uow: UnitOfWork,
        task_id: str,
        identity: IdentityContext,
        action: AuthzAction,
        decision: AuthzDecision | None,
        resource: dict | None,
    ) -> int:
        if decision is None:
            return await uow.events.latest_seq(task_id)
        latest = await uow.events.latest_seq(task_id)
        payload = self._authz_payload(identity, action, decision, resource)
        payload["resource_id"] = payload.get("resource_id") or task_id
        await uow.events.append(
            task_id,
            expected_seq=latest,
            event_type=EventType.AUTHZ_DECISION,
            payload=payload,
        )
        return latest + 1

    async def create_task(
        self,
        identity: IdentityContext,
        *,
        goal: str,
        client_request_id: str,
        harness_version: str,
        model_config: dict,
        budget: dict[str, int],
        priority: int = 0,
        run_at: datetime | None = None,
    ) -> Task:
        _validate_budget(budget)
        resource = {"tenant_id": identity.tenant_id, "user_id": identity.user_id}
        decision = await self._authorize(identity, AuthzAction.TASK_CREATE, resource)
        if decision is not None and not decision.allowed:
            raise Forbidden("AUTHZ_DENIED")
        async with self._uow() as uow:
            existing = await uow.tasks.get_by_client_request_id(
                identity.tenant_id, identity.user_id, client_request_id
            )
            if existing is not None:
                if existing.goal != goal:
                    raise InvalidTransition(
                        "client_request_id is already bound to a different goal"
                    )
                return existing

            if self._quota is not None:
                await self._quota.ensure_can_start(identity)

            if self._max_inflight:
                active = await uow.tasks.count_active()
                if active >= self._max_inflight:
                    raise QueueSaturated(limit=self._max_inflight, used=active)

            task = Task(
                tenant_id=identity.tenant_id,
                user_id=identity.user_id,
                goal=goal,
                harness_version=harness_version,
                model_config=model_config,
                budget=budget,
            )
            await uow.tasks.add(task, client_request_id)
            await uow.events.append(
                task.id,
                expected_seq=0,
                event_type=EventType.TASK_CREATED,
                payload={
                    "tenant_id": task.tenant_id,
                    "user_id": task.user_id,
                    "trace_id": getattr(identity, "trace_id", ""),
                    "scopes": sorted(identity.scopes),
                    "goal": task.goal,
                    "harness_version": task.harness_version,
                    "model_config": task.model_config,
                    "budget": task.budget,
                    "priority": priority,
                    "run_at": run_at.isoformat() if run_at else "",
                },
            )
            await self._append_authz_event(
                uow, task.id, identity, AuthzAction.TASK_CREATE, decision, resource
            )
            attempts = getattr(uow, "attempts", None)
            if attempts is not None:
                await attempts.enqueue(task.id, available_at=run_at, priority=priority)
            outbox = getattr(uow, "outbox", None)
            if outbox is not None:
                await outbox.enqueue(
                    "task.created",
                    {
                        "task_id": task.id,
                        "tenant_id": task.tenant_id,
                        "user_id": task.user_id,
                        "status": task.status.value,
                    },
                    now=utc_now(),
                )
            return task

    async def peek_task(self, task_id: str) -> Task | None:
        """Internal control-plane read; never expose this through an API route."""

        async with self._uow() as uow:
            return await uow.tasks.get(task_id)

    async def get_task(self, identity: IdentityContext, task_id: str) -> Task:
        async with self._uow() as uow:
            task = await uow.tasks.get(task_id)
        if task is None or not identity.owns(task.tenant_id, task.user_id):
            raise ResourceNotFound("Task not found")
        resource = {"tenant_id": task.tenant_id, "user_id": task.user_id, "id": task.id}
        decision = await self._authorize(identity, AuthzAction.TASK_READ, resource)
        if decision is not None and not decision.allowed:
            # A successful read must not mutate the event stream: SSE polls GET and
            # would otherwise generate an unbounded stream of bookkeeping events.
            # A denied read is recorded against the task it tried to read.
            async with self._uow() as uow:
                await self._append_authz_event(
                    uow, task.id, identity, AuthzAction.TASK_READ, decision, resource
                )
            raise Forbidden("AUTHZ_DENIED")
        return task

    async def list_events(
        self, identity: IdentityContext, task_id: str, after: int = 0
    ) -> list[TaskEvent]:
        await self.get_task(identity, task_id)
        async with self._uow() as uow:
            return [event async for event in uow.events.stream_after(task_id, after)]

    async def cancel_task(self, identity: IdentityContext, task_id: str) -> Task:
        async with self._uow() as uow:
            task = await uow.tasks.get(task_id)
            if task is None or not identity.owns(task.tenant_id, task.user_id):
                raise ResourceNotFound("Task not found")
            resource = {
                "tenant_id": task.tenant_id,
                "user_id": task.user_id,
                "id": task.id,
            }
        decision = await self._authorize(identity, AuthzAction.TASK_CANCEL, resource)
        if decision is not None and not decision.allowed:
            # The first transaction has closed; a denial event written inside it
            # would roll back with the Forbidden exception.
            async with self._uow() as uow:
                await self._append_authz_event(
                    uow, task.id, identity, AuthzAction.TASK_CANCEL, decision, resource
                )
            raise Forbidden("AUTHZ_DENIED")

        async with self._uow() as uow:
            task = await uow.tasks.get(task_id)
            if task is None or not identity.owns(task.tenant_id, task.user_id):
                raise ResourceNotFound("Task not found")
            if task.status in {TaskStatus.CANCELING, TaskStatus.CANCELED}:
                await self._append_authz_event(
                    uow, task.id, identity, AuthzAction.TASK_CANCEL, decision, resource
                )
                return task
            if task.status in {TaskStatus.SUCCEEDED, TaskStatus.FAILED}:
                raise InvalidTransition(f"Cannot cancel a task in {task.status}")

            target = (
                TaskStatus.CANCELED if task.status == TaskStatus.PENDING else TaskStatus.CANCELING
            )
            ensure_task_transition(task.status, target)
            previous = task.status
            latest_seq = await self._append_authz_event(
                uow, task.id, identity, AuthzAction.TASK_CANCEL, decision, resource
            )

            task.status = target
            task.updated_at = utc_now()
            saved = await uow.tasks.save(task, expected_version=task.version)
            await uow.events.append(
                task.id,
                expected_seq=latest_seq,
                event_type=(
                    EventType.TASK_CANCELED
                    if target == TaskStatus.CANCELED
                    else EventType.TASK_CANCEL_REQUESTED
                ),
                payload={"previous_status": previous.value, "status": target.value},
            )

        # Cancel propagation runs after the task transaction commits. A PENDING task
        # never had a worker, so its queued attempt is dropped outright. A running
        # task keeps its lease: the worker re-reads the projected status at the next
        # step boundary, commits TASK_CANCELED and only then completes the attempt.
        if target is TaskStatus.CANCELED:
            if self._attempts is not None:
                await self._attempts.cancel_for_task(task.id)
            return saved

        open_attempts = (
            await self._attempts.open_count(task.id) if self._attempts is not None else 0
        )
        if not open_attempts:
            # Nothing is running: a waiting or approval-parked task has no worker to
            # observe CANCELING, so close it now instead of leaving a dead status.
            finalized = await self._finalize_cancel(task.id)
            return finalized or saved
        return saved

    async def _finalize_cancel(self, task_id: str) -> Task | None:
        async with self._uow() as uow:
            task = await uow.tasks.get(task_id)
            if task is None or task.status is not TaskStatus.CANCELING:
                return task
            latest_seq = await uow.events.latest_seq(task.id)
            previous = task.status
            task.status = TaskStatus.CANCELED
            task.updated_at = utc_now()
            saved = await uow.tasks.save(task, expected_version=task.version)
            await uow.events.append(
                task.id,
                expected_seq=latest_seq,
                event_type=EventType.TASK_CANCELED,
                payload={"previous_status": previous.value, "status": "CANCELED"},
            )
            return saved
