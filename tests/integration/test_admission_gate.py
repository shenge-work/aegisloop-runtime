"""PostgreSQL admission: concurrent creates cannot oversubscribe the inflight cap."""

import asyncio
import os
import uuid

import pytest
import sqlalchemy as sa

from aegisloop.application.metering import MeteringService
from aegisloop.application.tasks import TaskService
from aegisloop.domain.errors import QueueSaturated
from aegisloop.domain.models import utc_now
from aegisloop.execution.queue_depth import QueueDepthMonitor
from aegisloop.execution.runner import TaskRunner
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from aegisloop.observability.telemetry import Telemetry
from aegisloop.security.identity import IdentityContext

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="AEGISLOOP_TEST_DATABASE_URL is not set"
)


def _identity(tenant: str = "tenant-a") -> IdentityContext:
    return IdentityContext(
        subject=f"{tenant}/user-a",
        tenant_id=tenant,
        user_id="user-a",
        scopes=frozenset({"tasks:write"}),
        session_id=None,
        policy_version="test",
    )


def _service(database: PostgresDatabase, limit: int) -> TaskService:
    return TaskService(
        unit_of_work=database.unit_of_work,
        attempts=database.attempt_queue,
        max_inflight=limit,
    )


async def _create(service: TaskService, tenant: str = "tenant-a"):
    return await service.create_task(
        _identity(tenant),
        goal="admission work",
        client_request_id=f"admission-{uuid.uuid4().hex[:8]}",
        harness_version="h1-basic-v1",
        model_config={"provider": "fake"},
        budget={"max_tokens": 10},
    )


@pytest.fixture
async def database():
    assert TEST_DATABASE_URL is not None
    db = PostgresDatabase(TEST_DATABASE_URL)
    async with db.sessionmaker() as session, session.begin():
        await session.execute(
            sa.text("TRUNCATE tasks, task_events, task_attempts, outbox RESTART IDENTITY")
        )
    try:
        yield db
    finally:
        await db.dispose()


async def test_concurrent_creates_respect_one_slot(database) -> None:
    service = _service(database, 1)
    results = await asyncio.gather(
        _create(service), _create(service, tenant="tenant-b"), return_exceptions=True
    )

    successes = [row for row in results if not isinstance(row, Exception)]
    rejections = [row for row in results if isinstance(row, QueueSaturated)]
    assert len(successes) == 1
    assert len(rejections) == 1
    async with database.sessionmaker() as session:
        assert (await session.execute(sa.text("SELECT count(*) FROM tasks"))).scalar_one() == 1
        assert (
            await session.execute(sa.text("SELECT count(*) FROM task_events"))
        ).scalar_one() == 1


async def test_queue_depth_counts_by_tenant_and_status(database) -> None:
    service = _service(database, 0)
    await _create(service)
    await _create(service)
    await _create(service, tenant="tenant-b")

    monitor = QueueDepthMonitor(database.sessionmaker, Telemetry())
    counts = await monitor.counts()
    assert ("tenant-a", "PENDING", 2) in counts
    assert ("tenant-b", "PENDING", 1) in counts
    assert await monitor.publish() == 3


class GateModel:
    def __init__(self) -> None:
        self.active = 0
        self.peak = 0

    async def invoke(self, _request: dict) -> dict:
        self.active += 1
        self.peak = max(self.peak, self.active)
        await asyncio.sleep(0.05)
        self.active -= 1
        return {
            "type": "final_answer",
            "content": "done",
            "usage": {"input_tokens": 1, "output_tokens": 1},
        }


async def test_model_gate_serializes_calls_across_workers(database) -> None:
    service = _service(database, 0)
    first = await _create(service)
    second = await _create(service, tenant="tenant-b")
    attempts = [
        await database.attempt_queue.claim_task(
            task.id, f"worker-{index}", now=utc_now(), lease_seconds=30
        )
        for index, task in enumerate((first, second))
    ]
    assert all(attempt is not None for attempt in attempts)

    model = GateModel()
    runner = TaskRunner(
        database.sessionmaker,
        model,
        max_steps=2,
        metering=MeteringService(price_version="test"),
        model_gate=asyncio.Semaphore(1),
    )
    await asyncio.gather(*(runner.handle(attempt) for attempt in attempts if attempt))

    assert model.peak == 1
