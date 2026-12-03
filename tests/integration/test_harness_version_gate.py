"""An unregistered harness version fails before TASK_STARTED and never calls the model."""

import os

import pytest
import sqlalchemy as sa

from aegisloop.application.tasks import TaskService
from aegisloop.domain.enums import EventType
from aegisloop.domain.models import utc_now
from aegisloop.execution.runner import TaskRunner
from aegisloop.infrastructure.models.fake import FakeModelProvider
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase, PostgresEventStore
from aegisloop.security.identity import IdentityContext

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="AEGISLOOP_TEST_DATABASE_URL is not set"
)


@pytest.fixture
async def database():
    db = PostgresDatabase(TEST_DATABASE_URL)
    async with db.sessionmaker() as session, session.begin():
        await session.execute(
            sa.text("TRUNCATE tasks, task_events, task_attempts, outbox RESTART IDENTITY")
        )
    try:
        yield db
    finally:
        await db.dispose()


async def _create(database, harness_version: str):
    identity = IdentityContext(
        subject="tenant-version/user-a",
        tenant_id="tenant-version",
        user_id="user-a",
        scopes=frozenset({"tasks:write"}),
        session_id=None,
        policy_version="test",
    )
    service = TaskService(unit_of_work=database.unit_of_work, attempts=database.attempt_queue)
    return await service.create_task(
        identity,
        goal="version gate",
        client_request_id=f"version-{harness_version}",
        harness_version=harness_version,
        model_config={"provider": "fake"},
        budget={"max_tokens": 100},
    )


async def test_unregistered_version_fails_before_start(database) -> None:
    task = await _create(database, "h0-legacy")
    attempt = await database.attempt_queue.claim_task(
        task.id, "worker-version", now=utc_now(), lease_seconds=30
    )
    assert attempt is not None

    model = FakeModelProvider()
    runner = TaskRunner(
        database.sessionmaker,
        model,
        max_steps=2,
        registered_harness_versions=["h1-basic-v1"],
    )
    await runner.handle(attempt)

    async with database.sessionmaker() as session:
        events = [event async for event in PostgresEventStore(session).stream_after(task.id, 0)]
    assert [event for event in events if event.event_type is EventType.TASK_STARTED] == []
    failed = [event for event in events if event.event_type is EventType.TASK_FAILED]
    assert len(failed) == 1
    failure = failed[0].payload["failure"]
    assert failure["code"] == "HARNESS_VERSION_MISMATCH"
    assert failure["pinned"] == "h0-legacy"
    assert failure["registered"] == ["h1-basic-v1"]
    assert model.requests == []


async def test_registered_version_still_runs(database) -> None:
    task = await _create(database, "h1-basic-v1")
    attempt = await database.attempt_queue.claim_task(
        task.id, "worker-version", now=utc_now(), lease_seconds=30
    )
    assert attempt is not None

    runner = TaskRunner(
        database.sessionmaker,
        FakeModelProvider(),
        max_steps=2,
        registered_harness_versions=["h1-basic-v1"],
    )
    await runner.handle(attempt)

    async with database.sessionmaker() as session:
        status = (
            await session.execute(
                sa.text("SELECT status FROM tasks WHERE id = :id"), {"id": task.id}
            )
        ).scalar_one()
    assert status == "SUCCEEDED"
