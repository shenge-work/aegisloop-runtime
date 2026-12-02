"""PostgreSQL-only guarantees: transactional rollback and durability across sessions."""

import os

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import StatementError
from sqlalchemy.ext.asyncio import create_async_engine

from aegisloop.application.tasks import TaskService
from aegisloop.domain.enums import EventType, TaskStatus
from aegisloop.domain.models import Task
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from aegisloop.security.identity import IdentityContext

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="AEGISLOOP_TEST_DATABASE_URL is not set; skipping PostgreSQL integration tests",
)


def identity() -> IdentityContext:
    return IdentityContext("subject", "tenant-a", "user-a", frozenset({"tasks:write"}), None, "v1")


@pytest.fixture
async def database():
    assert TEST_DATABASE_URL is not None
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    async with engine.begin() as connection:
        await connection.execute(sa.text("TRUNCATE tasks, task_events"))
    await engine.dispose()

    db = PostgresDatabase(TEST_DATABASE_URL)
    try:
        yield db
    finally:
        await db.dispose()


async def test_failed_event_rolls_back_task(database: PostgresDatabase) -> None:
    service = TaskService(unit_of_work=database.unit_of_work)
    task = Task(
        tenant_id="tenant-a",
        user_id="user-a",
        goal="rollback probe",
        harness_version="h1-basic-v1",
        model_config={"provider": "fake"},
        budget={"max_tokens": 10},
    )
    with pytest.raises(StatementError):
        async with service._uow() as uow:  # noqa: SLF001
            await uow.tasks.add(task, "rollback-probe")
            await uow.events.append(task.id, 0, EventType.TASK_CREATED, {"bad": {1, 2}})

    async with service._uow() as uow:  # noqa: SLF001
        assert await uow.tasks.get(task.id) is None


async def test_task_and_events_survive_a_new_session(database: PostgresDatabase) -> None:
    service = TaskService(unit_of_work=database.unit_of_work)
    created = await service.create_task(
        identity(),
        goal="durability probe",
        client_request_id="durability-1",
        harness_version="h1-basic-v1",
        model_config={"provider": "fake"},
        budget={"max_tokens": 10},
    )
    await service.cancel_task(identity(), created.id)

    reopened = PostgresDatabase(TEST_DATABASE_URL)
    try:
        service_after_restart = TaskService(unit_of_work=reopened.unit_of_work)
        loaded = await service_after_restart.get_task(identity(), created.id)
        assert loaded.status == TaskStatus.CANCELED
        events = await service_after_restart.list_events(identity(), created.id)
        assert [event.event_seq for event in events] == [1, 2]
    finally:
        await reopened.dispose()


async def test_duplicate_request_id_hits_unique_constraint(database: PostgresDatabase) -> None:
    service = TaskService(unit_of_work=database.unit_of_work)
    first = await service.create_task(
        identity(),
        goal="same goal",
        client_request_id="dup-1",
        harness_version="h1-basic-v1",
        model_config={"provider": "fake"},
        budget={"max_tokens": 10},
    )
    # Bypass the service-level lookup to prove the database enforces uniqueness too.
    async with service._uow() as uow:  # noqa: SLF001
        from aegisloop.domain.errors import Conflict

        with pytest.raises(Conflict):
            await uow.tasks.add(first, "dup-1")
