"""PostgreSQL plan approval: event stream, dispatch, rejection, expiration."""

import os
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine

from aegisloop.application.plans import PlanService
from aegisloop.application.tasks import TaskService
from aegisloop.domain.plan import PlanStatus
from aegisloop.infrastructure.persistence.governance import PostgresAuditStore
from aegisloop.infrastructure.persistence.plans import PostgresPlanStore
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from aegisloop.security.identity import IdentityContext

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs AEGISLOOP_TEST_DATABASE_URL")


def _creator() -> IdentityContext:
    return IdentityContext(
        "creator",
        "tenant-a",
        "user-a",
        frozenset({"tasks:write", "plans:write"}),
        None,
        "v1",
        frozenset({"owner"}),
    )


def _approver() -> IdentityContext:
    return IdentityContext(
        "approver",
        "tenant-a",
        "user-b",
        frozenset({"approvals:decide"}),
        None,
        "v1",
        frozenset({"approver"}),
    )


async def test_plan_events_and_dispatch_survive_in_postgres() -> None:
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    async with engine.begin() as connection:
        await connection.execute(
            sa.text(
                "TRUNCATE plan_requests, message_delivery, outbox, task_events, "
                "task_attempts, tasks, audit_log"
            )
        )
    await engine.dispose()
    database = PostgresDatabase(TEST_DATABASE_URL)
    try:
        tasks = TaskService(unit_of_work=database.unit_of_work, attempts=database.attempt_queue)
        store = PostgresPlanStore(database.sessionmaker)
        audit = PostgresAuditStore(database.sessionmaker)
        service = PlanService(store, tasks, audit=audit, ttl_seconds=900)
        plan = await service.propose(_creator(), goal="ship plan", steps=[{"title": "step one"}])
        assert [event["event_type"] for event in await store.events(plan.id)] == ["PLAN_PROPOSED"]
        decided = await service.decide(_approver(), plan.id, approve=True)
        assert decided.status is PlanStatus.DISPATCHED
        assert decided.task_id is not None
        task = await tasks.peek_task(decided.task_id)
        assert task is not None and "step one" in task.goal
        assert [event["event_type"] for event in await store.events(plan.id)] == [
            "PLAN_PROPOSED",
            "PLAN_APPROVED",
        ]
        assert (await audit.verify_chain("tenant-a")).ok

        second = await service.propose(_creator(), goal="drop plan", steps=[{"title": "step two"}])
        rejected = await service.decide(_approver(), second.id, approve=False, message="no")
        assert rejected.status is PlanStatus.REJECTED
        assert [event["event_type"] for event in await store.events(second.id)] == [
            "PLAN_PROPOSED",
            "PLAN_REJECTED",
        ]
    finally:
        await database.dispose()


async def test_plan_expiration_is_persisted() -> None:
    fixed = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
    database = PostgresDatabase(TEST_DATABASE_URL)
    try:
        tasks = TaskService(unit_of_work=database.unit_of_work, attempts=database.attempt_queue)
        store = PostgresPlanStore(database.sessionmaker)
        service = PlanService(store, tasks, ttl_seconds=1, clock=lambda: fixed)
        plan = await service.propose(_creator(), goal="expire", steps=[{"title": "wait"}])
        assert await service.sweep(now=fixed + timedelta(seconds=2)) >= 1
        saved = await store.get(plan.id)
        assert saved is not None and saved.status is PlanStatus.EXPIRED
    finally:
        await database.dispose()
