"""PostgreSQL task event commits wake SSE listeners via LISTEN/NOTIFY."""

import asyncio
import os
import time

import pytest

from aegisloop.application.tasks import TaskService
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from aegisloop.infrastructure.streaming import PostgresEventListener
from aegisloop.security.identity import IdentityContext

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")


@pytest.mark.skipif(not TEST_DATABASE_URL, reason="AEGISLOOP_TEST_DATABASE_URL is not set")
async def test_commit_notifies_the_task_channel() -> None:
    database = PostgresDatabase(TEST_DATABASE_URL)
    service = TaskService(unit_of_work=database.unit_of_work)
    identity = IdentityContext(
        "local-dev-subject",
        "local",
        "local",
        frozenset({"tasks:write", "tasks:read"}),
        None,
        "v1",
    )
    task = await service.create_task(
        identity,
        goal="notify",
        client_request_id=f"notify-{time.time_ns()}",
        harness_version="h1-basic-v1",
        model_config={"provider": "fake"},
        budget={"max_tokens": 10},
    )
    listener = PostgresEventListener(TEST_DATABASE_URL)
    try:
        await listener._ensure_connected()
        waiter = asyncio.create_task(listener.wait(task.id, 2))
        await asyncio.sleep(0.1)
        await service.cancel_task(identity, task.id)
        assert await waiter is True
    finally:
        await listener.close()
        await database.dispose()


@pytest.mark.skipif(not TEST_DATABASE_URL, reason="AEGISLOOP_TEST_DATABASE_URL is not set")
async def test_listener_reconnects_after_the_listen_connection_drops() -> None:
    listener = PostgresEventListener(TEST_DATABASE_URL)
    try:
        await listener._ensure_connected()
        first = listener._connection
        assert first is not None
        await first.close()
        for _ in range(20):
            await asyncio.sleep(0.2)
            if listener._connection is not None and not listener._connection.is_closed():
                break
        assert listener._connection is not None
        assert listener._connection is not first
        assert not listener._connection.is_closed()
    finally:
        await listener.close()
