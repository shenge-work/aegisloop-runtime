"""Two workers claim different attempts; the pool drains the queue without duplicates."""

import asyncio
import os
import uuid

import pytest
import sqlalchemy as sa

from aegisloop.application.tasks import TaskService
from aegisloop.execution.pool import WorkerPool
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
        scopes=frozenset(),
        session_id=None,
        policy_version="test",
    )


async def test_pool_drains_each_task_once() -> None:
    db = PostgresDatabase(TEST_DATABASE_URL)
    try:
        async with db.sessionmaker() as session, session.begin():
            await session.execute(sa.text("TRUNCATE tasks, task_events, task_attempts"))
        service = TaskService(unit_of_work=db.unit_of_work, attempts=db.attempt_queue)
        tasks = []
        for _ in range(3):
            tasks.append(
                await service.create_task(
                    _identity(),
                    goal="pool work",
                    client_request_id=f"pool-{uuid.uuid4().hex[:8]}",
                    harness_version="h1-basic-v1",
                    model_config={"provider": "fake"},
                    budget={"max_tokens": 100},
                )
            )

        seen: list[str] = []
        done = asyncio.Event()

        async def handler(attempt):
            seen.append(attempt.task_id)
            if len(seen) == len(tasks):
                done.set()

        pool = WorkerPool(
            db.attempt_queue,
            handler,
            size=2,
            lease_seconds=30,
            heartbeat_interval_seconds=10,
            poll_interval_seconds=0.05,
        )
        pool.start()
        try:
            await asyncio.wait_for(done.wait(), timeout=15)
        finally:
            await pool.stop()

        assert sorted(seen) == sorted(task.id for task in tasks)
        async with db.sessionmaker() as session:
            completed = (
                await session.execute(
                    sa.text("SELECT count(*) FROM task_attempts WHERE status = 'COMPLETED'")
                )
            ).scalar_one()
        assert completed == len(tasks)
    finally:
        await db.dispose()
