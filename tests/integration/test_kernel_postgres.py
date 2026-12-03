"""Kernel guarantees on PostgreSQL: same-transaction meter, ledger rebuild, audit chain."""

import asyncio
import os
from datetime import date
from decimal import Decimal

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine

from aegisloop.domain.audit import AuditEntry
from aegisloop.domain.metering import MeterEvent, MeterUnit, UsageSummary
from aegisloop.domain.tenancy import Tenant, TenantQuota
from aegisloop.infrastructure.persistence.governance import PostgresAuditStore
from aegisloop.infrastructure.persistence.kernel import (
    PostgresMeterReader,
    PostgresMeterStore,
    PostgresTenantStore,
)
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="AEGISLOOP_TEST_DATABASE_URL is not set; skipping PostgreSQL integration tests",
)


@pytest.fixture
async def database():
    assert TEST_DATABASE_URL is not None
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    async with engine.begin() as connection:
        await connection.execute(
            sa.text(
                "TRUNCATE tenants, tenant_quotas, meter_events, usage_ledger, audit_log "
                "RESTART IDENTITY"
            )
        )
    await engine.dispose()
    db = PostgresDatabase(TEST_DATABASE_URL)
    try:
        yield db
    finally:
        await db.dispose()


async def test_meter_rows_and_ledger_commit_together(database) -> None:
    events = [
        MeterEvent(
            tenant_id="tenant-a",
            task_id="task-1",
            unit=MeterUnit.INPUT_TOKEN,
            quantity=1000,
            unit_price_micros=Decimal("1.5"),
            price_version="settings-v1",
        ),
        MeterEvent(
            tenant_id="tenant-a",
            task_id="task-1",
            unit=MeterUnit.OUTPUT_TOKEN,
            quantity=200,
            unit_price_micros=Decimal("4"),
            price_version="settings-v1",
        ),
    ]
    async with database.sessionmaker() as session, session.begin():
        await PostgresMeterStore(session).record(events)

    reader = PostgresMeterReader(database.sessionmaker)
    summary = await reader.summary("tenant-a", since=date.min)
    assert summary.input_tokens == 1000
    assert summary.output_tokens == 200
    assert summary.cost_micros == 1500 + 800

    rebuilt = await reader.rebuild_ledger("tenant-a")
    rebuilt_total = UsageSummary(tenant_id="tenant-a")
    for row in rebuilt.values():
        rebuilt_total.input_tokens += row.input_tokens
        rebuilt_total.output_tokens += row.output_tokens
        rebuilt_total.cost_micros += row.cost_micros
    assert rebuilt_total.cost_micros == summary.cost_micros


async def test_rollback_removes_event_and_meter_reading(database) -> None:
    class Boom(Exception):
        pass

    try:
        async with database.sessionmaker() as session:
            async with session.begin():
                await PostgresMeterStore(session).record(
                    [
                        MeterEvent(
                            tenant_id="tenant-a",
                            task_id="task-1",
                            unit=MeterUnit.INPUT_TOKEN,
                            quantity=10,
                        )
                    ]
                )
                raise Boom()
    except Boom:
        pass

    reader = PostgresMeterReader(database.sessionmaker)
    summary = await reader.summary("tenant-a", since=date.min)
    assert summary.total_tokens == 0


async def test_audit_chain_survives_concurrent_appends(database) -> None:
    store = PostgresAuditStore(database.sessionmaker)

    def entry(action: str) -> AuditEntry:
        return AuditEntry(
            tenant_id="tenant-a",
            user_id="user-a",
            actor_subject="subject-a",
            action=action,
            resource_type="task",
            resource_id="task-1",
            decision="allow",
            policy_version="v1",
            trace_id="trace-1",
        )

    await asyncio.gather(*(store.append(entry(f"action.{i}")) for i in range(5)))

    async with database.sessionmaker() as session:
        seqs = (
            await session.execute(
                sa.text(
                    "SELECT chain_seq FROM audit_log WHERE tenant_id='tenant-a' ORDER BY chain_seq"
                )
            )
        ).scalars()
    assert list(seqs) == [1, 2, 3, 4, 5]
    assert (await store.verify_chain("tenant-a")).ok is True


async def test_audit_chain_detects_a_database_level_edit(database) -> None:
    store = PostgresAuditStore(database.sessionmaker)
    await store.append(
        AuditEntry(
            tenant_id="tenant-a",
            user_id="user-a",
            actor_subject="subject-a",
            action="task.create",
            resource_type="task",
            resource_id="task-1",
            decision="allow",
            policy_version="v1",
            trace_id="trace-1",
        )
    )
    async with database.sessionmaker() as session, session.begin():
        await session.execute(
            sa.text(
                "UPDATE audit_log SET decision='deny' WHERE tenant_id='tenant-a' AND chain_seq=1"
            )
        )
    result = await store.verify_chain("tenant-a")
    assert result.ok is False
    assert result.broken_at_seq == 1


async def test_tenant_store_round_trips_quota(database) -> None:
    store = PostgresTenantStore(database.sessionmaker)
    tenant = Tenant(id="tenant-a", name="Tenant A", plan="team")
    await store.put_tenant(tenant)
    await store.put_quota(TenantQuota(tenant_id="tenant-a", max_concurrent_tasks=3))

    loaded = await store.get_tenant("tenant-a")
    assert loaded is not None and loaded.plan == "team"
    quota = await store.get_quota("tenant-a")
    assert quota is not None and quota.max_concurrent_tasks == 3
