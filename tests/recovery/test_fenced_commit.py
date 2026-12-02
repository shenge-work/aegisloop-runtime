"""Fenced commits against a real event store: stale or canceled workers cannot write."""

import os
from datetime import timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine

from aegisloop.application.tasks import TaskService
from aegisloop.domain.enums import EventType, TaskStatus
from aegisloop.domain.errors import StaleFencingToken
from aegisloop.domain.models import utc_now
from aegisloop.execution.fenced import FencedEventStore
from aegisloop.execution.reaper import Reaper
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from aegisloop.security.identity import IdentityContext

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="AEGISLOOP_TEST_DATABASE_URL is not set; skipping fenced commit tests",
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


async def _task(service: TaskService, request_id: str = "fence-1"):
    return await service.create_task(
        identity(),
        goal="fenced commit probe",
        client_request_id=request_id,
        harness_version="h1-basic-v1",
        model_config={"provider": "fake"},
        budget={"max_tokens": 100},
    )


async def test_lease_holder_can_commit_an_event(database: PostgresDatabase) -> None:
    service = TaskService(unit_of_work=database.unit_of_work, attempts=database.attempt_queue)
    task = await _task(service)
    queue = database.attempt_queue
    await queue.enqueue(task.id)

    start = utc_now()
    attempt = await queue.claim("worker-a", now=start, lease_seconds=30)
    assert attempt is not None

    fenced = FencedEventStore(
        # EventStore writes go through the same unit of work boundary.
        _EventStoreAdapter(database),
        queue,
    )
    event = await fenced.append(attempt, EventType.TASK_STARTED, {"status": "RUNNING"}, now=start)
    assert event.event_seq == 2
    assert event.fencing_token == attempt.fencing_token


async def test_canceled_task_rejects_late_commit(database: PostgresDatabase) -> None:
    service = TaskService(unit_of_work=database.unit_of_work, attempts=database.attempt_queue)
    task = await _task(service, "fence-cancel")
    queue = database.attempt_queue
    await queue.enqueue(task.id)

    start = utc_now()
    attempt = await queue.claim("worker-a", now=start, lease_seconds=60)
    assert attempt is not None

    await service.cancel_task(identity(), task.id)
    assert (await service.get_task(identity(), task.id)).status == TaskStatus.CANCELED

    fenced = FencedEventStore(_EventStoreAdapter(database), queue)
    with pytest.raises(StaleFencingToken):
        await fenced.append(attempt, EventType.TASK_STARTED, {"late": True}, now=start)

    assert await database_event_count(database, task.id) == 2


async def test_old_worker_loses_commit_rights_after_takeover(database: PostgresDatabase) -> None:
    service = TaskService(unit_of_work=database.unit_of_work, attempts=database.attempt_queue)
    task = await _task(service, "fence-takeover")
    queue = database.attempt_queue
    await queue.enqueue(task.id)

    start = utc_now()
    old = await queue.claim("worker-a", now=start, lease_seconds=10)
    assert old is not None

    later = start + timedelta(seconds=20)
    assert await Reaper(queue).reclaim_expired(now=later) == 1
    new = await queue.claim("worker-b", now=later, lease_seconds=30)
    assert new is not None and new.fencing_token == old.fencing_token + 1

    fenced = FencedEventStore(_EventStoreAdapter(database), queue)
    with pytest.raises(StaleFencingToken):
        await fenced.append(old, EventType.TASK_STARTED, {"stale": True}, now=later)

    event = await fenced.append(new, EventType.TASK_STARTED, {"fresh": True}, now=later)
    assert event.fencing_token == new.fencing_token
    assert await database_event_count(database, task.id) == 2


class _EventStoreAdapter:
    """Runs each event append in its own unit of work, as the worker does."""

    def __init__(self, database: PostgresDatabase) -> None:
        self._database = database

    async def append(self, task_id, expected_seq, event_type, payload, fencing_token=0):
        async with self._database.unit_of_work() as uow:
            return await uow.events.append(
                task_id, expected_seq, event_type, payload, fencing_token=fencing_token
            )

    async def latest_seq(self, task_id: str) -> int:
        async with self._database.unit_of_work() as uow:
            return await uow.events.latest_seq(task_id)


async def database_event_count(database: PostgresDatabase, task_id: str) -> int:
    async with database.unit_of_work() as uow:
        return await uow.events.latest_seq(task_id)
