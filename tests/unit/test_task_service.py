import pytest

from aegisloop.application.tasks import TaskService
from aegisloop.domain.enums import TaskStatus
from aegisloop.domain.errors import InvalidTransition, ResourceNotFound
from aegisloop.infrastructure.persistence.in_memory import (
    InMemoryEventStore,
    InMemoryTaskRepository,
)
from aegisloop.security.identity import IdentityContext


def identity(user_id: str = "user-a") -> IdentityContext:
    return IdentityContext(user_id, "tenant-a", user_id, frozenset({"tasks:write"}), None, "v1")


def service() -> TaskService:
    return TaskService(InMemoryTaskRepository(), InMemoryEventStore())


async def create(service: TaskService, request_id: str = "request-1", goal: str = "research"):
    return await service.create_task(
        identity(),
        goal=goal,
        client_request_id=request_id,
        harness_version="h1-basic-v1",
        model_config={"provider": "fake", "model": "fake-v1"},
        budget={"max_tokens": 1000},
    )


async def test_create_is_idempotent_and_appends_one_event() -> None:
    task_service = service()
    first = await create(task_service)
    second = await create(task_service)
    assert first.id == second.id
    assert len(await task_service.list_events(identity(), first.id)) == 1


async def test_request_id_cannot_be_reused_for_another_goal() -> None:
    task_service = service()
    await create(task_service)
    with pytest.raises(InvalidTransition):
        await create(task_service, goal="different goal")


async def test_cancel_pending_task_is_idempotent() -> None:
    task_service = service()
    task = await create(task_service)
    canceled = await task_service.cancel_task(identity(), task.id)
    repeated = await task_service.cancel_task(identity(), task.id)
    assert canceled.status == TaskStatus.CANCELED
    assert repeated.status == TaskStatus.CANCELED
    assert len(await task_service.list_events(identity(), task.id)) == 2


async def test_other_user_cannot_read_task() -> None:
    task_service = service()
    task = await create(task_service)
    with pytest.raises(ResourceNotFound):
        await task_service.get_task(identity("user-b"), task.id)
