"""A created task is executed by the resident worker pool with no manual enqueue."""

import asyncio
import os
import uuid

import pytest
import sqlalchemy as sa

from aegisloop.application.tasks import TaskService
from aegisloop.execution.pool import WorkerPool
from aegisloop.execution.runner import TaskRunner
from aegisloop.infrastructure.models.fake import FakeModelProvider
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


async def test_pool_runs_a_created_task_to_success() -> None:
    db = PostgresDatabase(TEST_DATABASE_URL)
    try:
        async with db.sessionmaker() as session, session.begin():
            await session.execute(sa.text("TRUNCATE tasks, task_events, task_attempts"))
        service = TaskService(unit_of_work=db.unit_of_work, attempts=db.attempt_queue)
        task = await service.create_task(
            _identity(),
            goal="finish without a manual enqueue",
            client_request_id=f"daemon-{uuid.uuid4().hex[:8]}",
            harness_version="h1-basic-v1",
            model_config={"provider": "fake"},
            budget={"max_tokens": 1_000},
        )

        model = FakeModelProvider(
            [
                {
                    "type": "final_answer",
                    "content": "done",
                    "usage": {"prompt_tokens": 20, "completion_tokens": 5},
                }
            ]
        )
        pool = WorkerPool(
            db.attempt_queue,
            TaskRunner(db.sessionmaker, model, max_steps=3).handle,
            size=1,
            lease_seconds=30,
            heartbeat_interval_seconds=10,
            poll_interval_seconds=0.05,
        )
        pool.start()
        try:
            for _ in range(100):
                async with db.sessionmaker() as session:
                    status = (
                        await session.execute(
                            sa.text("SELECT status FROM tasks WHERE id = :id"),
                            {"id": task.id},
                        )
                    ).scalar_one()
                if status in {"SUCCEEDED", "FAILED"}:
                    break
                await asyncio.sleep(0.1)
        finally:
            await pool.stop()

        assert status == "SUCCEEDED"
        async with db.sessionmaker() as session:
            events = (
                (
                    await session.execute(
                        sa.text(
                            "SELECT event_type FROM task_events WHERE task_id = :id "
                            "ORDER BY event_seq"
                        ),
                        {"id": task.id},
                    )
                )
                .scalars()
                .all()
            )
            usage = (
                (
                    await session.execute(
                        sa.text("SELECT tokens_used, tool_calls_used FROM tasks WHERE id = :id"),
                        {"id": task.id},
                    )
                )
                .mappings()
                .one()
            )
        assert events == [
            "TASK_CREATED",
            "TASK_STARTED",
            "PROMPT_RENDERED",
            "MODEL_RESULT_COMMITTED",
            "TASK_SUCCEEDED",
        ]
        assert usage["tokens_used"] == 25
        assert usage["tool_calls_used"] == 0
    finally:
        await db.dispose()
