"""Scheduling on PostgreSQL: priority, run_at, tenant fairness, cancel, triggers."""

import os
import uuid
from datetime import timedelta

import pytest
import sqlalchemy as sa

from aegisloop.application.tasks import TaskService
from aegisloop.application.triggers import TriggerService
from aegisloop.domain.enums import TaskStatus
from aegisloop.domain.errors import ResourceNotFound
from aegisloop.domain.models import utc_now
from aegisloop.execution.runner import TaskRunner
from aegisloop.execution.trigger_scheduler import TriggerScheduler
from aegisloop.infrastructure.models.fake import FakeModelProvider
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from aegisloop.infrastructure.persistence.triggers import PostgresTriggerStore
from aegisloop.security.identity import IdentityContext

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="AEGISLOOP_TEST_DATABASE_URL is not set"
)

BUDGET = {"max_tokens": 1000, "max_tool_calls": 4}


@pytest.fixture
async def database():
    assert TEST_DATABASE_URL is not None
    db = PostgresDatabase(TEST_DATABASE_URL)
    async with db.sessionmaker() as session, session.begin():
        await session.execute(
            sa.text(
                "TRUNCATE tasks, task_events, task_attempts, checkpoints, tool_invocations, "
                "memory_records, outbox, approvals, audit_log, meter_events, usage_ledger, "
                "task_triggers RESTART IDENTITY"
            )
        )
    try:
        yield db
    finally:
        await db.dispose()


def _identity(tenant: str = "tenant-a", user: str = "user-a") -> IdentityContext:
    return IdentityContext(
        subject=f"{tenant}/{user}",
        tenant_id=tenant,
        user_id=user,
        scopes=frozenset({"tools:call"}),
        session_id=None,
        policy_version="test",
    )


def _tasks(database: PostgresDatabase) -> TaskService:
    return TaskService(unit_of_work=database.unit_of_work, attempts=database.attempt_queue)


async def _create(
    database: PostgresDatabase,
    identity: IdentityContext,
    *,
    client_id: str | None = None,
    priority: int = 0,
    run_at=None,
) -> str:
    task = await _tasks(database).create_task(
        identity,
        goal="do the thing",
        client_request_id=client_id or str(uuid.uuid4()),
        harness_version="h1-basic-v1",
        model_config={"provider": "fake"},
        budget=BUDGET,
        priority=priority,
        run_at=run_at,
    )
    return task.id


async def test_priority_outranks_arrival_order(database: PostgresDatabase):
    low = await _create(database, _identity(), priority=0)
    high = await _create(database, _identity(), priority=9)
    middle = await _create(database, _identity(), priority=5)

    first = await database.attempt_queue.claim("w1", now=utc_now(), lease_seconds=30)
    second = await database.attempt_queue.claim("w2", now=utc_now(), lease_seconds=30)
    third = await database.attempt_queue.claim("w3", now=utc_now(), lease_seconds=30)

    assert [first.task_id, second.task_id, third.task_id] == [high, middle, low]
    assert first.priority == 9


async def test_run_at_holds_the_attempt_until_it_is_due(database: PostgresDatabase):
    later = await _create(database, _identity(), run_at=utc_now() + timedelta(minutes=5))
    now = await _create(database, _identity())

    claimed = await database.attempt_queue.claim("w1", now=utc_now(), lease_seconds=30)
    assert claimed is not None and claimed.task_id == now
    assert await database.attempt_queue.claim("w2", now=utc_now(), lease_seconds=30) is None

    future = utc_now() + timedelta(minutes=6)
    claimed = await database.attempt_queue.claim("w3", now=future, lease_seconds=30)
    assert claimed is not None and claimed.task_id == later


async def test_tenant_fairness_defers_a_backlog_tenant(database: PostgresDatabase):
    a_first = await _create(database, _identity("tenant-a"), priority=100)
    claimed = await database.attempt_queue.claim("w1", now=utc_now(), lease_seconds=30)
    assert claimed is not None and claimed.task_id == a_first

    await database.attempt_queue.mark_running(
        claimed.id, "w1", claimed.fencing_token, now=utc_now()
    )
    a_second = await _create(database, _identity("tenant-a"), priority=100)
    b_task = await _create(database, _identity("tenant-b"), priority=0)

    next_claim = await database.attempt_queue.claim("w2", now=utc_now(), lease_seconds=30)
    assert next_claim is not None and next_claim.task_id == b_task
    del a_second


async def test_cancel_pending_task_is_terminal_and_drops_the_attempt(database: PostgresDatabase):
    task_id = await _create(database, _identity())

    task = await _tasks(database).cancel_task(_identity(), task_id)

    assert task.status is TaskStatus.CANCELED
    assert await database.attempt_queue.open_count(task_id) == 0
    assert await database.attempt_queue.claim("w1", now=utc_now(), lease_seconds=30) is None


async def test_cancel_task_parks_in_canceling_while_a_worker_holds_it(
    database: PostgresDatabase,
):
    task_id = await _create(database, _identity())
    claimed = await database.attempt_queue.claim("w1", now=utc_now(), lease_seconds=30)
    assert claimed is not None
    await database.attempt_queue.mark_running(
        claimed.id, "w1", claimed.fencing_token, now=utc_now()
    )
    async with database.unit_of_work() as uow:
        task = await uow.tasks.get(task_id)
        task.status = TaskStatus.RUNNING
        await uow.tasks.save(task, expected_version=task.version)

    task = await _tasks(database).cancel_task(_identity(), task_id)

    assert task.status is TaskStatus.CANCELING
    assert await database.attempt_queue.open_count(task_id) == 1
    await database.attempt_queue.verify(claimed.id, "w1", claimed.fencing_token, now=utc_now())


async def test_worker_observing_canceling_commits_the_terminal_state(
    database: PostgresDatabase,
):
    task_id = await _create(database, _identity())
    attempt = await database.attempt_queue.claim_task(
        task_id, "worker-a", now=utc_now(), lease_seconds=30
    )
    assert attempt is not None
    await database.attempt_queue.mark_running(
        attempt.id, "worker-a", attempt.fencing_token, now=utc_now()
    )
    async with database.unit_of_work() as uow:
        task = await uow.tasks.get(task_id)
        task.status = TaskStatus.RUNNING
        await uow.tasks.save(task, expected_version=task.version)

    assert (await _tasks(database).cancel_task(_identity(), task_id)).status is (
        TaskStatus.CANCELING
    )
    model = FakeModelProvider([{"content": "should never be asked"}])
    runner = TaskRunner(database.sessionmaker, model, max_steps=4)
    await runner.handle(attempt)

    async with database.unit_of_work() as uow:
        task = await uow.tasks.get(task_id)
    assert task.status is TaskStatus.CANCELED
    assert model.requests == []
    # The worker, not the runner, owns the lease lifecycle.
    await database.attempt_queue.complete(attempt.id, "worker-a", attempt.fencing_token)
    assert await database.attempt_queue.open_count(task_id) == 0


async def test_cancel_without_a_live_worker_finalizes_immediately(
    database: PostgresDatabase,
):
    task_id = await _create(database, _identity())
    claimed = await database.attempt_queue.claim("w1", now=utc_now(), lease_seconds=30)
    assert claimed is not None
    await database.attempt_queue.complete(claimed.id, "w1", claimed.fencing_token)
    async with database.unit_of_work() as uow:
        task = await uow.tasks.get(task_id)
        task.status = TaskStatus.WAITING_APPROVAL
        await uow.tasks.save(task, expected_version=task.version)

    task = await _tasks(database).cancel_task(_identity(), task_id)

    assert task.status is TaskStatus.CANCELED
    async with database.sessionmaker() as session:
        events = (
            (
                await session.execute(
                    sa.text(
                        "SELECT event_type FROM task_events WHERE task_id = :t "
                        "ORDER BY event_seq DESC LIMIT 2"
                    ),
                    {"t": task_id},
                )
            )
            .scalars()
            .all()
        )
    assert events[0] == "TASK_CANCELED"


async def test_trigger_fires_once_per_slot_and_advances(database: PostgresDatabase):
    store = PostgresTriggerStore(database.sessionmaker)
    service = TriggerService(store)
    scheduler = TriggerScheduler(store, _tasks(database))

    trigger = await service.create(
        _identity(),
        goal="poll the inbox",
        kind="interval",
        interval_seconds=60,
        start_at=utc_now() - timedelta(seconds=1),
    )
    first_slot = trigger.next_run_at

    assert await scheduler.tick() == 1
    assert await scheduler.tick() == 0  # already advanced past the slot

    refreshed = await store.get(trigger.id)
    assert refreshed is not None
    assert refreshed.next_run_at == first_slot + timedelta(seconds=60)

    async with database.sessionmaker() as session:
        tasks = (
            (await session.execute(sa.text("SELECT client_request_id FROM tasks"))).scalars().all()
        )
    assert tasks == [f"trigger:{trigger.id}:{first_slot.isoformat()}"]


async def test_one_shot_trigger_disables_after_firing(database: PostgresDatabase):
    store = PostgresTriggerStore(database.sessionmaker)
    service = TriggerService(store)
    scheduler = TriggerScheduler(store, _tasks(database))

    trigger = await service.create(
        _identity(),
        goal="one time",
        kind="once",
        interval_seconds=5,
        start_at=utc_now() - timedelta(seconds=1),
    )

    assert await scheduler.tick() == 1
    refreshed = await store.get(trigger.id)
    assert refreshed is not None and refreshed.enabled is False
    assert await scheduler.tick() == 0


async def test_trigger_scope_is_tenant_and_owner_bound(database: PostgresDatabase):
    store = PostgresTriggerStore(database.sessionmaker)
    service = TriggerService(store)
    trigger = await service.create(_identity(), goal="mine", kind="interval", interval_seconds=60)

    assert [item.id for item in await service.list(_identity())] == [trigger.id]
    assert await service.list(_identity("tenant-b")) == []
    with pytest.raises(ResourceNotFound):
        await service.get(_identity("tenant-b"), trigger.id)
