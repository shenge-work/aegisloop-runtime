"""Creating a task and queueing its first attempt commit in one transaction."""

import os
import uuid

import pytest
import sqlalchemy as sa

from aegisloop.application.tasks import TaskService
from aegisloop.domain.errors import Conflict
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from aegisloop.security.identity import IdentityContext

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="AEGISLOOP_TEST_DATABASE_URL is not set"
)


def _identity() -> IdentityContext:
    return IdentityContext(
        subject="tenant-a/user-a",
        tenant_id="tenant-a",
        user_id="user-a",
        scopes=frozenset({"tools:call"}),
        session_id=None,
        policy_version="test",
    )


async def _attempts(db: PostgresDatabase, task_id: str) -> list[dict]:
    async with db.sessionmaker() as session:
        rows = (
            await session.execute(
                sa.text(
                    "SELECT status, count(*) AS n FROM task_attempts "
                    "WHERE task_id = :id GROUP BY status"
                ),
                {"id": task_id},
            )
        ).mappings()
        return [dict(row) for row in rows]


async def _truncate(db: PostgresDatabase) -> None:
    async with db.sessionmaker() as session, session.begin():
        await session.execute(sa.text("TRUNCATE tasks, task_events, task_attempts"))


async def test_create_enqueues_exactly_one_attempt() -> None:
    db = PostgresDatabase(TEST_DATABASE_URL)
    try:
        await _truncate(db)
        service = TaskService(unit_of_work=db.unit_of_work, attempts=db.attempt_queue)
        request_id = f"enqueue-{uuid.uuid4().hex[:8]}"
        task = await service.create_task(
            _identity(),
            goal="queue me",
            client_request_id=request_id,
            harness_version="h1-basic-v1",
            model_config={"provider": "fake"},
            budget={"max_tokens": 100},
        )
        assert await _attempts(db, task.id) == [{"status": "QUEUED", "n": 1}]

        replay = await service.create_task(
            _identity(),
            goal="queue me",
            client_request_id=request_id,
            harness_version="h1-basic-v1",
            model_config={"provider": "fake"},
            budget={"max_tokens": 100},
        )
        assert replay.id == task.id
        assert await _attempts(db, task.id) == [{"status": "QUEUED", "n": 1}]

        with pytest.raises(Conflict):
            await db.attempt_queue.enqueue(task.id)
    finally:
        await db.dispose()


async def test_invalid_budget_is_rejected_before_any_write() -> None:
    db = PostgresDatabase(TEST_DATABASE_URL)
    try:
        await _truncate(db)
        service = TaskService(unit_of_work=db.unit_of_work, attempts=db.attempt_queue)
        with pytest.raises(ValueError):
            await service.create_task(
                _identity(),
                goal="negative budget",
                client_request_id=f"bad-{uuid.uuid4().hex[:8]}",
                harness_version="h1-basic-v1",
                model_config={"provider": "fake"},
                budget={"max_tokens": -1},
            )
        async with db.sessionmaker() as session:
            count = (await session.execute(sa.text("SELECT count(*) FROM tasks"))).scalar_one()
        assert count == 0
    finally:
        await db.dispose()
