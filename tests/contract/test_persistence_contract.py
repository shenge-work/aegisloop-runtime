"""Persistence contract: memory and PostgreSQL adapters must behave identically."""

import os

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine

from aegisloop.application.tasks import TaskService
from aegisloop.domain.enums import EventType, TaskStatus
from aegisloop.domain.errors import Conflict, InvalidTransition
from aegisloop.infrastructure.persistence.in_memory import (
    InMemoryEventStore,
    InMemoryTaskRepository,
)
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from aegisloop.security.identity import IdentityContext

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")


def identity(user_id: str = "user-a") -> IdentityContext:
    return IdentityContext(user_id, "tenant-a", user_id, frozenset({"tasks:write"}), None, "v1")


async def _truncate(url: str) -> None:
    engine = create_async_engine(url, pool_pre_ping=True)
    async with engine.begin() as connection:
        await connection.execute(sa.text("TRUNCATE tasks, task_events"))
    await engine.dispose()


@pytest.fixture(params=["memory", "postgres"])
async def service(request):
    if request.param == "memory":
        yield TaskService(InMemoryTaskRepository(), InMemoryEventStore())
        return

    if not TEST_DATABASE_URL:
        pytest.skip("AEGISLOOP_TEST_DATABASE_URL is not set; skipping PostgreSQL contract run")

    await _truncate(TEST_DATABASE_URL)
    database = PostgresDatabase(TEST_DATABASE_URL)
    try:
        yield TaskService(unit_of_work=database.unit_of_work)
    finally:
        await database.dispose()


async def _create(service: TaskService, request_id: str = "request-1", goal: str = "research"):
    return await service.create_task(
        identity(),
        goal=goal,
        client_request_id=request_id,
        harness_version="h1-basic-v1",
        model_config={"provider": "fake", "model": "fake-v1"},
        budget={"max_tokens": 1000},
    )


async def test_create_is_idempotent(service: TaskService) -> None:
    first = await _create(service)
    second = await _create(service)
    assert first.id == second.id
    assert len(await service.list_events(identity(), first.id)) == 1


async def test_same_request_id_with_other_goal_is_rejected(service: TaskService) -> None:
    await _create(service)
    with pytest.raises(InvalidTransition):
        await _create(service, goal="different goal")


async def test_events_are_ordered_and_resumable(service: TaskService) -> None:
    task = await _create(service)
    canceled = await service.cancel_task(identity(), task.id)
    assert canceled.status == TaskStatus.CANCELED
    repeated = await service.cancel_task(identity(), task.id)
    assert repeated.status == TaskStatus.CANCELED

    events = await service.list_events(identity(), task.id)
    assert [event.event_seq for event in events] == [1, 2]
    tail = await service.list_events(identity(), task.id, after=1)
    assert [event.event_seq for event in tail] == [2]


async def test_task_is_visible_to_owner_only(service: TaskService) -> None:
    task = await _create(service)
    from aegisloop.domain.errors import ResourceNotFound

    with pytest.raises(ResourceNotFound):
        await service.get_task(identity("user-b"), task.id)


async def test_data_survives_a_new_transaction(service: TaskService) -> None:
    task = await _create(service)
    fresh = TaskService(unit_of_work=lambda: service._uow())  # noqa: SLF001
    loaded = await fresh.get_task(identity(), task.id)
    assert loaded.goal == task.goal
    assert loaded.status == TaskStatus.PENDING


async def test_stale_version_is_rejected(service: TaskService) -> None:
    task = await _create(service)
    async with service._uow() as uow:  # noqa: SLF001
        loaded = await uow.tasks.get(task.id)
        assert loaded is not None
        await uow.tasks.save(loaded, expected_version=loaded.version)
        with pytest.raises(Conflict):
            await uow.tasks.save(loaded, expected_version=loaded.version)


async def test_stale_event_sequence_is_rejected(service: TaskService) -> None:
    task = await _create(service)
    async with service._uow() as uow:  # noqa: SLF001
        with pytest.raises(Conflict):
            await uow.events.append(task.id, 0, EventType.TASK_STARTED, {})
