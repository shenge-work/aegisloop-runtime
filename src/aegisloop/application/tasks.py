"""TaskService: control-plane commands over a transactional unit of work."""

from collections.abc import Callable

from aegisloop.application.ports import (
    AttemptStore,
    EventStore,
    OutboxStore,
    TaskRepository,
    UnitOfWork,
)
from aegisloop.domain.enums import EventType, TaskStatus
from aegisloop.domain.errors import InvalidTransition, ResourceNotFound
from aegisloop.domain.models import Task, TaskEvent, utc_now
from aegisloop.domain.state_machine import ensure_task_transition
from aegisloop.security.identity import IdentityContext


class NullUnitOfWork:
    """Development boundary: no database transaction, keeps adapters pluggable."""

    def __init__(
        self, tasks: TaskRepository, events: EventStore, outbox: OutboxStore | None = None
    ) -> None:
        self.tasks = tasks
        self.events = events
        self.outbox = outbox

    async def __aenter__(self) -> UnitOfWork:
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> bool:
        return False


class TaskService:
    def __init__(
        self,
        tasks: TaskRepository | None = None,
        events: EventStore | None = None,
        unit_of_work: Callable[[], UnitOfWork] | None = None,
        attempts: AttemptStore | None = None,
    ) -> None:
        if unit_of_work is None:
            if tasks is None or events is None:
                raise ValueError("Provide either tasks and events, or a unit_of_work factory")
            unit_of_work = lambda: NullUnitOfWork(tasks, events)  # noqa: E731
        self._uow = unit_of_work
        self._attempts = attempts

    async def create_task(
        self,
        identity: IdentityContext,
        *,
        goal: str,
        client_request_id: str,
        harness_version: str,
        model_config: dict,
        budget: dict[str, int],
    ) -> Task:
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
                    "goal": task.goal,
                    "harness_version": task.harness_version,
                    "model_config": task.model_config,
                    "budget": task.budget,
                },
            )
            outbox = getattr(uow, "outbox", None)
            if outbox is not None:
                await outbox.enqueue(
                    "task.created",
                    {"task_id": task.id, "status": task.status.value},
                    now=utc_now(),
                )
            return task

    async def get_task(self, identity: IdentityContext, task_id: str) -> Task:
        async with self._uow() as uow:
            task = await uow.tasks.get(task_id)
        if task is None or not identity.owns(task.tenant_id, task.user_id):
            raise ResourceNotFound("Task not found")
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
            if task.status in {TaskStatus.CANCELING, TaskStatus.CANCELED}:
                return task
            if task.status in {TaskStatus.SUCCEEDED, TaskStatus.FAILED}:
                raise InvalidTransition(f"Cannot cancel a task in {task.status}")

            target = (
                TaskStatus.CANCELED if task.status == TaskStatus.PENDING else TaskStatus.CANCELING
            )
            ensure_task_transition(task.status, target)
            previous = task.status
            latest_seq = await uow.events.latest_seq(task.id)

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

        # Cancel propagation runs after the task transaction commits. A worker that
        # still holds a lease fails its fenced commit because the attempt is CANCELED.
        if self._attempts is not None:
            await self._attempts.cancel_for_task(task.id)
        return saved
