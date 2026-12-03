"""The task-created outbox message is delivered once and confirmed."""

import os
import uuid

import pytest
import sqlalchemy as sa

from aegisloop.application.outbox import OutboxDispatcher
from aegisloop.application.tasks import TaskService
from aegisloop.infrastructure.persistence.outbox import PostgresOutboxStore
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from aegisloop.security.identity import IdentityContext

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="AEGISLOOP_TEST_DATABASE_URL is not set"
)


async def test_task_created_message_is_drained() -> None:
    db = PostgresDatabase(TEST_DATABASE_URL)
    try:
        async with db.sessionmaker() as session, session.begin():
            await session.execute(sa.text("TRUNCATE tasks, task_events, task_attempts, outbox"))
        service = TaskService(unit_of_work=db.unit_of_work, attempts=db.attempt_queue)
        await service.create_task(
            IdentityContext(
                subject="tenant-a/user-a",
                tenant_id="tenant-a",
                user_id="user-a",
                scopes=frozenset(),
                session_id=None,
                policy_version="test",
            ),
            goal="emit an outbox row",
            client_request_id=f"outbox-{uuid.uuid4().hex[:8]}",
            harness_version="h1-basic-v1",
            model_config={"provider": "fake"},
            budget={"max_tokens": 100},
        )

        delivered: list[str] = []

        async def handler(message):
            delivered.append(message.topic)

        store = PostgresOutboxStore(db.sessionmaker)
        assert len(await store.pending(limit=10)) == 1
        drained = await OutboxDispatcher(store, handler).drain()
        assert drained == 1
        assert delivered == ["task.created"]
        assert await store.pending(limit=10) == []
    finally:
        await db.dispose()
