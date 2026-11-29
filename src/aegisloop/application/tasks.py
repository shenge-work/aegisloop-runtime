from aegisloop.application.ports import EventStore, TaskRepository
from aegisloop.domain.enums import EventType, TaskStatus
from aegisloop.domain.errors import InvalidTransition, ResourceNotFound
from aegisloop.domain.models import Task, TaskEvent, utc_now
from aegisloop.domain.state_machine import ensure_task_transition
from aegisloop.security.identity import IdentityContext


class TaskService:
    def __init__(self, tasks: TaskRepository, events: EventStore) -> None:
        self._tasks = tasks
        self._events = events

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
        existing = await self._tasks.get_by_client_request_id(
            identity.tenant_id, identity.user_id, client_request_id
        )
        if existing is not None:
            if existing.goal != goal:
                raise InvalidTransition("client_request_id is already bound to a different goal")
            return existing

        task = Task(
            tenant_id=identity.tenant_id,
            user_id=identity.user_id,
            goal=goal,
            harness_version=harness_version,
            model_config=model_config,
            budget=budget,
        )
        await self._tasks.add(task, client_request_id)
        await self._events.append(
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
        return task

    async def get_task(self, identity: IdentityContext, task_id: str) -> Task:
        task = await self._tasks.get(task_id)
        if task is None or not identity.owns(task.tenant_id, task.user_id):
            raise ResourceNotFound("Task not found")
        return task

    async def list_events(
        self, identity: IdentityContext, task_id: str, after: int = 0
    ) -> list[TaskEvent]:
        await self.get_task(identity, task_id)
        return [event async for event in self._events.stream_after(task_id, after)]

    async def cancel_task(self, identity: IdentityContext, task_id: str) -> Task:
        task = await self.get_task(identity, task_id)
        if task.status in {TaskStatus.CANCELING, TaskStatus.CANCELED}:
            return task
        if task.status in {TaskStatus.SUCCEEDED, TaskStatus.FAILED}:
            raise InvalidTransition(f"Cannot cancel a task in {task.status}")

        target = TaskStatus.CANCELED if task.status == TaskStatus.PENDING else TaskStatus.CANCELING
        ensure_task_transition(task.status, target)
        previous = task.status
        latest_seq = await self._events.latest_seq(task.id)
        task.status = target
        task.updated_at = utc_now()
        saved = await self._tasks.save(task, expected_version=task.version)
        await self._events.append(
            task.id,
            expected_seq=latest_seq,
            event_type=(
                EventType.TASK_CANCELED
                if target == TaskStatus.CANCELED
                else EventType.TASK_CANCEL_REQUESTED
            ),
            payload={"previous_status": previous, "status": target},
        )
        return saved
