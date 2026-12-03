"""PostgreSQL proof: delivery attempts are task events and audit-chain entries."""

import os

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine

from aegisloop.application.delivery import DeliveryRecorder
from aegisloop.application.outbox import OutboxDispatcher
from aegisloop.application.tasks import TaskService
from aegisloop.domain.delivery import DeliveryStatus
from aegisloop.domain.enums import EventType
from aegisloop.infrastructure.persistence.delivery import PostgresDeliveryStore
from aegisloop.infrastructure.persistence.governance import PostgresAuditStore
from aegisloop.infrastructure.persistence.outbox import PostgresOutboxStore
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase, PostgresEventStore
from aegisloop.security.identity import IdentityContext

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs AEGISLOOP_TEST_DATABASE_URL")


async def test_delivery_failure_and_retry_are_replayable_and_auditable() -> None:
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    async with engine.begin() as connection:
        await connection.execute(
            sa.text("TRUNCATE message_delivery, outbox, task_events, tasks, audit_log")
        )
    await engine.dispose()
    database = PostgresDatabase(TEST_DATABASE_URL)
    try:
        service = TaskService(unit_of_work=database.unit_of_work)
        identity = IdentityContext(
            "user-a", "tenant-a", "user-a", frozenset({"tasks:write"}), None, "v1"
        )
        task = await service.create_task(
            identity,
            goal="ship a receipt",
            client_request_id="req-delivery-1",
            harness_version="h1-basic-v1",
            model_config={"model": "fake"},
            budget={"max_tokens": 1000},
        )
        outbox_store = PostgresOutboxStore(database.sessionmaker)
        pending = await outbox_store.pending(limit=10)
        assert len(pending) == 1

        recorder = DeliveryRecorder(
            PostgresDeliveryStore(database.sessionmaker),
            session_factory=database.sessionmaker,
            audit=PostgresAuditStore(database.sessionmaker),
        )
        calls = {"n": 0}

        async def flaky(_message) -> None:
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("sink offline")

        dispatcher = OutboxDispatcher(
            outbox_store, flaky, delivery=recorder, continue_on_error=True
        )
        assert await dispatcher.drain() == 0
        receipt_store = PostgresDeliveryStore(database.sessionmaker)
        failed = await receipt_store.get(pending[0].id)
        assert failed is not None
        assert failed.status is DeliveryStatus.FAILED
        assert failed.attempts == 1
        assert failed.task_id == task.id

        assert await dispatcher.drain() == 1
        delivered = await receipt_store.get(pending[0].id)
        assert delivered is not None
        assert delivered.status is DeliveryStatus.DELIVERED
        assert delivered.attempts == 2

        async with database.sessionmaker() as session:
            events = PostgresEventStore(session)
            rows = [event async for event in events.stream_after(task.id, seq=0)]
        assert [row.event_type for row in rows] == [
            EventType.TASK_CREATED,
            EventType.DELIVERY_ATTEMPTED,
            EventType.DELIVERY_FAILED,
            EventType.DELIVERY_ATTEMPTED,
        ]
        verification = await PostgresAuditStore(database.sessionmaker).verify_chain("tenant-a")
        assert verification.ok
        assert verification.checked == 4
    finally:
        await database.dispose()
