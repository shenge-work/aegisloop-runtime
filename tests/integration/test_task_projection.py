"""The task read model follows committed events in the same transaction."""

import os

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import StatementError
from sqlalchemy.ext.asyncio import create_async_engine

from aegisloop.application.tasks import TaskService
from aegisloop.domain.enums import EventType, TaskStatus
from aegisloop.domain.models import utc_now
from aegisloop.execution.fenced import FencedEventStore
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase, PostgresEventStore
from aegisloop.infrastructure.persistence.projection import PostgresTaskProjector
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
        await connection.execute(sa.text("TRUNCATE tasks, task_events, task_attempts"))
    await engine.dispose()

    db = PostgresDatabase(TEST_DATABASE_URL)
    try:
        yield db
    finally:
        await db.dispose()


async def _create_claimed(db: PostgresDatabase):
    service = TaskService(unit_of_work=db.unit_of_work)
    task = await service.create_task(
        identity(),
        goal="project a terminal state",
        client_request_id="projector-1",
        harness_version="h1-basic-v1",
        model_config={"provider": "fake"},
        budget={"max_tokens": 100},
    )
    attempt = await db.attempt_queue.claim("worker-a", now=utc_now(), lease_seconds=60)
    assert attempt is not None
    return service, task, attempt


async def _append(db: PostgresDatabase, attempt, event_type: EventType, payload: dict) -> None:
    async with db.sessionmaker() as session, session.begin():
        fenced = FencedEventStore(PostgresEventStore(session), db.attempt_queue)
        await fenced.append(
            attempt,
            event_type,
            payload,
            now=utc_now(),
            projector=PostgresTaskProjector(session),
        )


async def test_start_then_success_projects_the_task_row(database: PostgresDatabase) -> None:
    service, task, attempt = await _create_claimed(database)

    await _append(database, attempt, EventType.TASK_STARTED, {"worker_id": "worker-a"})
    assert (await service.get_task(identity(), task.id)).status is TaskStatus.RUNNING

    await _append(database, attempt, EventType.TASK_SUCCEEDED, {"model_calls": 1})
    assert (await service.get_task(identity(), task.id)).status is TaskStatus.SUCCEEDED


async def test_approval_expiry_projects_failed(database: PostgresDatabase) -> None:
    service, task, attempt = await _create_claimed(database)

    await _append(database, attempt, EventType.TASK_STARTED, {})
    await _append(database, attempt, EventType.APPROVAL_REQUESTED, {"action": "write_report"})
    assert (await service.get_task(identity(), task.id)).status is TaskStatus.WAITING_APPROVAL

    await _append(database, attempt, EventType.APPROVAL_EXPIRED, {"message": "ttl passed"})
    assert (await service.get_task(identity(), task.id)).status is TaskStatus.FAILED


async def test_projection_rolls_back_with_the_event(database: PostgresDatabase) -> None:
    service, task, attempt = await _create_claimed(database)
    await _append(database, attempt, EventType.TASK_STARTED, {})

    with pytest.raises(StatementError):
        async with database.sessionmaker() as session, session.begin():
            fenced = FencedEventStore(PostgresEventStore(session), database.attempt_queue)
            await fenced.append(
                attempt,
                EventType.TASK_FAILED,
                {"failure": {1, 2}},
                now=utc_now(),
                projector=PostgresTaskProjector(session),
            )

    assert (await service.get_task(identity(), task.id)).status is TaskStatus.RUNNING

    async with database.sessionmaker() as session:
        seq = (
            await session.execute(
                sa.text("SELECT COUNT(*) FROM task_events WHERE task_id = :task"),
                {"task": task.id},
            )
        ).scalar_one()
    assert seq == 2
