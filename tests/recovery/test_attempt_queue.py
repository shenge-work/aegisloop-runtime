"""Lease queue contract: memory and PostgreSQL must behave the same."""

import asyncio
import os
from datetime import timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine

from aegisloop.domain.enums import AttemptStatus
from aegisloop.domain.errors import StaleFencingToken
from aegisloop.domain.models import utc_now
from aegisloop.execution.reaper import Reaper
from aegisloop.execution.worker import AgentWorker
from aegisloop.infrastructure.persistence.in_memory import InMemoryAttemptQueue
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")


@pytest.fixture(params=["memory", "postgres"])
async def queue(request):
    if request.param == "memory":
        yield InMemoryAttemptQueue()
        return

    if not TEST_DATABASE_URL:
        pytest.skip("AEGISLOOP_TEST_DATABASE_URL is not set; skipping PostgreSQL lease run")

    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    async with engine.begin() as connection:
        await connection.execute(sa.text("TRUNCATE tasks, task_events, task_attempts"))
    await engine.dispose()

    database = PostgresDatabase(TEST_DATABASE_URL)
    try:
        yield database.attempt_queue
    finally:
        await database.dispose()


async def test_claim_marks_attempt_leased(queue) -> None:
    await queue.enqueue("task-1")
    now = utc_now()
    attempt = await queue.claim("worker-a", now=now, lease_seconds=30)

    assert attempt is not None
    assert attempt.status == AttemptStatus.LEASED
    assert attempt.lease_owner == "worker-a"
    assert attempt.fencing_token == 1
    assert attempt.lease_expires_at is not None and attempt.lease_expires_at > now


async def test_second_worker_cannot_claim_a_live_lease(queue) -> None:
    await queue.enqueue("task-1")
    now = utc_now()
    first = await queue.claim("worker-a", now=now, lease_seconds=30)
    second = await queue.claim("worker-b", now=now, lease_seconds=30)
    assert first is not None
    assert second is None


async def test_empty_queue_returns_none(queue) -> None:
    assert await queue.claim("worker-a", now=utc_now(), lease_seconds=30) is None


async def test_reaper_reclaims_expired_lease_with_higher_token(queue) -> None:
    await queue.enqueue("task-1")
    start = utc_now()
    first = await queue.claim("worker-a", now=start, lease_seconds=30)
    assert first is not None

    later = start + timedelta(seconds=60)
    assert await Reaper(queue).reclaim_expired(now=later) == 1

    second = await queue.claim("worker-b", now=later, lease_seconds=30)
    assert second is not None
    assert second.fencing_token == first.fencing_token + 1
    assert second.retry_count == 1
    assert second.lease_owner == "worker-b"


async def test_expired_lease_blocks_heartbeat_and_verify(queue) -> None:
    await queue.enqueue("task-1")
    start = utc_now()
    attempt = await queue.claim("worker-a", now=start, lease_seconds=10)
    assert attempt is not None

    later = start + timedelta(seconds=20)
    assert (
        await queue.heartbeat(
            attempt.id, "worker-a", attempt.fencing_token, now=later, lease_seconds=10
        )
        is False
    )
    with pytest.raises(StaleFencingToken):
        await queue.verify(attempt.id, "worker-a", attempt.fencing_token, now=later)


async def test_stale_worker_cannot_heartbeat_after_takeover(queue) -> None:
    await queue.enqueue("task-1")
    start = utc_now()
    old = await queue.claim("worker-a", now=start, lease_seconds=10)
    assert old is not None

    later = start + timedelta(seconds=20)
    await Reaper(queue).reclaim_expired(now=later)
    new = await queue.claim("worker-b", now=later, lease_seconds=30)
    assert new is not None

    assert (
        await queue.heartbeat(old.id, "worker-a", old.fencing_token, now=later, lease_seconds=30)
        is False
    )
    assert await queue.complete(old.id, "worker-a", old.fencing_token) is False


async def test_heartbeat_renews_a_live_lease(queue) -> None:
    await queue.enqueue("task-1")
    start = utc_now()
    attempt = await queue.claim("worker-a", now=start, lease_seconds=10)
    assert attempt is not None

    later = start + timedelta(seconds=5)
    assert await queue.heartbeat(
        attempt.id, "worker-a", attempt.fencing_token, now=later, lease_seconds=10
    )


async def test_canceled_task_is_not_claimable(queue) -> None:
    await queue.enqueue("task-1")
    start = utc_now()
    first = await queue.claim("worker-a", now=start, lease_seconds=30)
    assert first is not None

    assert await queue.cancel_for_task("task-1") == 1
    with pytest.raises(StaleFencingToken):
        await queue.verify(first.id, "worker-a", first.fencing_token, now=start)
    assert await queue.claim("worker-b", now=start, lease_seconds=30) is None


async def test_worker_completes_a_claimed_attempt(queue) -> None:
    await queue.enqueue("task-1")
    worker = AgentWorker(queue, "worker-a", lease_seconds=30)
    attempt = await worker.run_once()
    assert attempt is not None

    fresh = await queue.claim("worker-b", now=utc_now(), lease_seconds=30)
    assert fresh is None


async def test_worker_handler_runs_under_a_valid_lease(queue) -> None:
    calls: list[str] = []

    async def handler(attempt) -> None:
        await queue.verify(attempt.id, attempt.lease_owner, attempt.fencing_token, now=utc_now())
        calls.append(attempt.id)

    await queue.enqueue("task-1")
    worker = AgentWorker(queue, "worker-a", lease_seconds=30, handler=handler)
    attempt = await worker.run_once()
    assert attempt is not None and calls == [attempt.id]


async def test_one_hundred_concurrent_claims_yield_one_lease(queue) -> None:
    if isinstance(queue, InMemoryAttemptQueue):
        pytest.skip("concurrent claim contention requires real row locks")
    await queue.enqueue("task-1")
    now = utc_now()

    results = await asyncio.gather(
        *[queue.claim(f"worker-{index}", now=now, lease_seconds=30) for index in range(100)]
    )
    winners = [attempt for attempt in results if attempt is not None]
    assert len(winners) == 1
    assert winners[0].fencing_token == 1
