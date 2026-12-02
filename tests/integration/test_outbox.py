"""Outbox: the side effect commits with the event, delivery is at-least-once."""

import os

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine

from aegisloop.application.outbox import OutboxDispatcher
from aegisloop.application.tasks import TaskService
from aegisloop.domain.models import utc_now
from aegisloop.infrastructure.persistence.outbox import (
    InMemoryOutboxStore,
    PostgresOutboxStore,
)
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from aegisloop.security.identity import IdentityContext

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")


@pytest.fixture(params=["memory", "postgres"])
async def store(request):
    if request.param == "memory":
        yield InMemoryOutboxStore()
        return
    if not TEST_DATABASE_URL:
        pytest.skip("AEGISLOOP_TEST_DATABASE_URL is not set; skipping PostgreSQL outbox run")
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    async with engine.begin() as connection:
        await connection.execute(sa.text("TRUNCATE outbox, tool_invocations"))
    await engine.dispose()
    database = PostgresDatabase(TEST_DATABASE_URL)
    try:
        yield PostgresOutboxStore(database.sessionmaker)
    finally:
        await database.dispose()


async def test_drain_publishes_a_message_once(store) -> None:
    await store.enqueue("task.created", {"task_id": "task-1"}, now=utc_now())

    delivered: list[str] = []

    async def handler(message) -> None:
        delivered.append(message.id)

    dispatcher = OutboxDispatcher(store, handler)
    assert await dispatcher.drain() == 1
    assert await dispatcher.drain() == 0
    assert len(delivered) == 1


async def test_handler_failure_keeps_the_message_pending(store) -> None:
    await store.enqueue("task.created", {"task_id": "task-1"}, now=utc_now())
    consumer_effects: dict[str, int] = {}
    attempts = {"n": 0}

    async def flaky_handler(message) -> None:
        attempts["n"] += 1
        consumer_effects.setdefault(message.id, 0)
        consumer_effects[message.id] += 1
        if attempts["n"] == 1:
            raise RuntimeError("downstream unavailable")

    dispatcher = OutboxDispatcher(store, flaky_handler)
    with pytest.raises(RuntimeError):
        await dispatcher.drain()

    pending = await store.pending(limit=10)
    assert len(pending) == 1 and pending[0].attempts == 1

    assert await dispatcher.drain() == 1
    assert await store.pending(limit=10) == []
    assert consumer_effects[pending[0].id] == 2, "at-least-once: the consumer saw it twice"


@pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs PostgreSQL")
async def test_task_event_and_outbox_commit_together() -> None:
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    async with engine.begin() as connection:
        await connection.execute(sa.text("TRUNCATE tasks, task_events, outbox"))
    await engine.dispose()

    database = PostgresDatabase(TEST_DATABASE_URL)
    try:
        service = TaskService(unit_of_work=database.unit_of_work)
        identity = IdentityContext(
            "user-a", "tenant-a", "user-a", frozenset({"tasks:write"}), None, "v1"
        )
        task = await service.create_task(
            identity,
            goal="prove outbox commit",
            client_request_id="req-outbox-1",
            harness_version="h1-basic-v1",
            model_config={"model": "fake"},
            budget={"max_tokens": 1000},
        )

        outbox = PostgresOutboxStore(database.sessionmaker)
        messages = await outbox.pending(limit=10)
        assert len(messages) == 1
        assert messages[0].topic == "task.created"
        assert messages[0].payload["task_id"] == task.id
    finally:
        await database.dispose()


@pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs PostgreSQL")
async def test_outbox_row_disappears_when_the_transaction_rolls_back() -> None:
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    async with engine.begin() as connection:
        await connection.execute(sa.text("TRUNCATE outbox"))
    await engine.dispose()

    database = PostgresDatabase(TEST_DATABASE_URL)
    try:
        with pytest.raises(RuntimeError):
            async with database.unit_of_work() as uow:
                await uow.outbox.enqueue("task.created", {"task_id": "doomed"}, now=utc_now())
                raise RuntimeError("business failure after the event")

        assert await PostgresOutboxStore(database.sessionmaker).pending(limit=10) == []
    finally:
        await database.dispose()
