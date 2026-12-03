"""Tenant registry, quota counters, and usage ledger adapters."""

import asyncio
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aegisloop.domain.metering import MeterEvent, MeterUnit, UsageSummary
from aegisloop.domain.tenancy import QuotaCounts, Tenant, TenantQuota
from aegisloop.infrastructure.persistence.tables import (
    meter_events,
    tenant_quotas,
    tenants,
    usage_ledger,
)


class InMemoryTenantStore:
    def __init__(self) -> None:
        self._tenants: dict[str, Tenant] = {}
        self._quotas: dict[str, TenantQuota] = {}
        self._lock = asyncio.Lock()

    async def get_tenant(self, tenant_id: str) -> Tenant | None:
        return self._tenants.get(tenant_id)

    async def put_tenant(self, tenant: Tenant) -> None:
        async with self._lock:
            self._tenants[tenant.id] = tenant

    async def get_quota(self, tenant_id: str) -> TenantQuota | None:
        return self._quotas.get(tenant_id)

    async def put_quota(self, quota: TenantQuota) -> None:
        async with self._lock:
            self._quotas[quota.tenant_id] = quota


class PostgresTenantStore:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    async def get_tenant(self, tenant_id: str) -> Tenant | None:
        async with self._sessions() as session:
            row = (
                (await session.execute(sa.select(tenants).where(tenants.c.id == tenant_id)))
                .mappings()
                .first()
            )
        if row is None:
            return None
        return Tenant(
            id=row["id"],
            name=row["name"],
            plan=row["plan"],
            isolation_mode=row["isolation_mode"],
            status=row["status"],
            created_at=row["created_at"],
        )

    async def put_tenant(self, tenant: Tenant) -> None:
        async with self._sessions() as session, session.begin():
            statement = (
                pg_insert(tenants)
                .values(
                    id=tenant.id,
                    name=tenant.name,
                    plan=tenant.plan,
                    isolation_mode=tenant.isolation_mode,
                    status=tenant.status,
                    created_at=tenant.created_at,
                )
                .on_conflict_do_update(
                    index_elements=[tenants.c.id],
                    set_={
                        "name": tenant.name,
                        "plan": tenant.plan,
                        "isolation_mode": tenant.isolation_mode,
                        "status": tenant.status,
                    },
                )
            )
            await session.execute(statement)

    async def get_quota(self, tenant_id: str) -> TenantQuota | None:
        async with self._sessions() as session:
            row = (
                (
                    await session.execute(
                        sa.select(tenant_quotas).where(tenant_quotas.c.tenant_id == tenant_id)
                    )
                )
                .mappings()
                .first()
            )
        if row is None:
            return None
        return TenantQuota(
            tenant_id=row["tenant_id"],
            max_concurrent_tasks=row["max_concurrent_tasks"],
            max_tasks_per_day=row["max_tasks_per_day"],
            max_tokens_per_month=row["max_tokens_per_month"],
            max_cost_micros_per_month=row["max_cost_micros_per_month"],
        )

    async def put_quota(self, quota: TenantQuota) -> None:
        async with self._sessions() as session, session.begin():
            statement = (
                pg_insert(tenant_quotas)
                .values(
                    tenant_id=quota.tenant_id,
                    max_concurrent_tasks=quota.max_concurrent_tasks,
                    max_tasks_per_day=quota.max_tasks_per_day,
                    max_tokens_per_month=quota.max_tokens_per_month,
                    max_cost_micros_per_month=quota.max_cost_micros_per_month,
                    updated_at=datetime.now(UTC),
                )
                .on_conflict_do_update(
                    index_elements=[tenant_quotas.c.tenant_id],
                    set_={
                        "max_concurrent_tasks": quota.max_concurrent_tasks,
                        "max_tasks_per_day": quota.max_tasks_per_day,
                        "max_tokens_per_month": quota.max_tokens_per_month,
                        "max_cost_micros_per_month": quota.max_cost_micros_per_month,
                        "updated_at": datetime.now(UTC),
                    },
                )
            )
            await session.execute(statement)


class InMemoryMeterStore:
    """Meter facts plus the same projection shape as PostgreSQL."""

    def __init__(self) -> None:
        self._events: list[MeterEvent] = []
        self._ledger: dict[tuple[str, date], UsageSummary] = {}
        self._lock = asyncio.Lock()

    async def record(self, events: list[MeterEvent]) -> None:
        if not events:
            return
        async with self._lock:
            for event in events:
                self._events.append(event)
                summary = self._ledger.get((event.tenant_id, event.day))
                if summary is None:
                    summary = UsageSummary(tenant_id=event.tenant_id)
                    self._ledger[(event.tenant_id, event.day)] = summary
                summary.add(event)

    async def summary(
        self, tenant_id: str, *, since: date, until: date | None = None
    ) -> UsageSummary:
        until = until or date.max
        total = UsageSummary(tenant_id=tenant_id)
        for (row_tenant, day), summary in self._ledger.items():
            if row_tenant != tenant_id or day < since or day > until:
                continue
            total.input_tokens += summary.input_tokens
            total.output_tokens += summary.output_tokens
            total.tool_calls += summary.tool_calls
            total.storage_bytes += summary.storage_bytes
            total.wall_ms += summary.wall_ms
            total.cost_micros += summary.cost_micros
        return total

    async def events_for_task(self, task_id: str) -> list[MeterEvent]:
        return [event for event in self._events if event.task_id == task_id]

    async def rebuild_ledger(self) -> dict[tuple[str, date], UsageSummary]:
        rebuilt: dict[tuple[str, date], UsageSummary] = {}
        for event in self._events:
            summary = rebuilt.setdefault(
                (event.tenant_id, event.day), UsageSummary(tenant_id=event.tenant_id)
            )
            summary.add(event)
        return rebuilt


class PostgresMeterStore:
    """Writes meter facts into the caller's transaction, then upserts the ledger.

    Constructed with an existing session so the insert shares the transaction that
    commits the business event. A rollback removes the event and the meter row
    together, which is the only way "no consumption without an event" stays true.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def record(self, events: list[MeterEvent]) -> None:
        if not events:
            return
        for event in events:
            await self._session.execute(
                sa.insert(meter_events).values(
                    id=event.id,
                    tenant_id=event.tenant_id,
                    task_id=event.task_id,
                    step_seq=event.step_seq,
                    unit=event.unit.value,
                    quantity=event.quantity,
                    unit_price_micros=event.unit_price_micros,
                    price_version=event.price_version,
                    source=event.source,
                    trace_id=event.trace_id,
                    day=event.day,
                    created_at=event.created_at,
                )
            )
            await self._session.execute(
                pg_insert(usage_ledger)
                .values(
                    tenant_id=event.tenant_id,
                    day=event.day,
                    input_tokens=event.quantity if event.unit.value == "input_token" else 0,
                    output_tokens=event.quantity if event.unit.value == "output_token" else 0,
                    tool_calls=event.quantity if event.unit.value == "tool_call" else 0,
                    storage_bytes=event.quantity if event.unit.value == "storage_byte" else 0,
                    wall_ms=event.quantity if event.unit.value == "wall_ms" else 0,
                    cost_micros=event.amount_micros,
                    updated_at=datetime.now(UTC),
                )
                .on_conflict_do_update(
                    index_elements=[usage_ledger.c.tenant_id, usage_ledger.c.day],
                    set_={
                        "input_tokens": usage_ledger.c.input_tokens
                        + (event.quantity if event.unit.value == "input_token" else 0),
                        "output_tokens": usage_ledger.c.output_tokens
                        + (event.quantity if event.unit.value == "output_token" else 0),
                        "tool_calls": usage_ledger.c.tool_calls
                        + (event.quantity if event.unit.value == "tool_call" else 0),
                        "storage_bytes": usage_ledger.c.storage_bytes
                        + (event.quantity if event.unit.value == "storage_byte" else 0),
                        "wall_ms": usage_ledger.c.wall_ms
                        + (event.quantity if event.unit.value == "wall_ms" else 0),
                        "cost_micros": usage_ledger.c.cost_micros + event.amount_micros,
                        "updated_at": datetime.now(UTC),
                    },
                )
            )


class PostgresMeterReader:
    """Read-side queries use their own session; they never share a worker transaction."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    async def summary(
        self, tenant_id: str, *, since: date, until: date | None = None
    ) -> UsageSummary:
        query = sa.select(
            sa.func.coalesce(sa.func.sum(usage_ledger.c.input_tokens), 0),
            sa.func.coalesce(sa.func.sum(usage_ledger.c.output_tokens), 0),
            sa.func.coalesce(sa.func.sum(usage_ledger.c.tool_calls), 0),
            sa.func.coalesce(sa.func.sum(usage_ledger.c.storage_bytes), 0),
            sa.func.coalesce(sa.func.sum(usage_ledger.c.wall_ms), 0),
            sa.func.coalesce(sa.func.sum(usage_ledger.c.cost_micros), 0),
        ).where(usage_ledger.c.tenant_id == tenant_id, usage_ledger.c.day >= since)
        if until is not None:
            query = query.where(usage_ledger.c.day <= until)
        async with self._sessions() as session:
            row = (await session.execute(query)).one()
        return UsageSummary(
            tenant_id=tenant_id,
            input_tokens=int(row[0]),
            output_tokens=int(row[1]),
            tool_calls=int(row[2]),
            storage_bytes=int(row[3]),
            wall_ms=int(row[4]),
            cost_micros=int(row[5]),
        )

    async def rebuild_ledger(self, tenant_id: str) -> dict[date, UsageSummary]:
        """Recompute the ledger from meter facts; used by reconciliation tests."""

        async with self._sessions() as session:
            rows = (
                await session.execute(
                    sa.select(meter_events).where(meter_events.c.tenant_id == tenant_id)
                )
            ).mappings()
        rebuilt: dict[date, UsageSummary] = {}
        for row in rows:
            summary = rebuilt.setdefault(row["day"], UsageSummary(tenant_id=tenant_id))
            summary.add(_meter_from_row(row))
        return rebuilt


class PostgresQuotaCounter:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    async def counts(self, tenant_id: str, *, now: datetime) -> QuotaCounts:
        from aegisloop.infrastructure.persistence.tables import tasks

        day_start = datetime(now.year, now.month, now.day, tzinfo=UTC)
        month_start = date(now.year, now.month, 1)
        async with self._sessions() as session:
            concurrent = (
                await session.execute(
                    sa.select(sa.func.count())
                    .select_from(tasks)
                    .where(
                        tasks.c.tenant_id == tenant_id,
                        tasks.c.status.in_(("RUNNING", "WAITING_APPROVAL", "CANCELING", "PENDING")),
                    )
                )
            ).scalar_one()
            today = (
                await session.execute(
                    sa.select(sa.func.count())
                    .select_from(tasks)
                    .where(tasks.c.tenant_id == tenant_id, tasks.c.created_at >= day_start)
                )
            ).scalar_one()
            usage_row = (
                await session.execute(
                    sa.select(
                        sa.func.coalesce(
                            sa.func.sum(usage_ledger.c.input_tokens + usage_ledger.c.output_tokens),
                            0,
                        ),
                        sa.func.coalesce(sa.func.sum(usage_ledger.c.cost_micros), 0),
                    )
                    .select_from(usage_ledger)
                    .where(usage_ledger.c.tenant_id == tenant_id, usage_ledger.c.day >= month_start)
                )
            ).one()
        return QuotaCounts(
            concurrent_tasks=int(concurrent),
            tasks_today=int(today),
            tokens_this_month=int(usage_row[0]),
            cost_micros_this_month=int(usage_row[1]),
        )


@dataclass
class InMemoryQuotaCounter:
    """Dev adapter: counts tasks in the in-memory repository and usage in the meter."""

    tasks: Any
    meter: InMemoryMeterStore

    async def counts(self, tenant_id: str, *, now: datetime) -> QuotaCounts:
        day_start = datetime(now.year, now.month, now.day, tzinfo=UTC)
        month_start = date(now.year, now.month, 1)
        count_fn = getattr(self.tasks, "count_for_tenant", None)
        if count_fn is None:
            return QuotaCounts()
        concurrent, today = await count_fn(tenant_id, day_start=day_start)
        usage = await self.meter.summary(tenant_id, since=month_start)
        return QuotaCounts(
            concurrent_tasks=concurrent,
            tasks_today=today,
            tokens_this_month=usage.total_tokens,
            cost_micros_this_month=usage.cost_micros,
        )


def _meter_from_row(row: Any) -> MeterEvent:
    return MeterEvent(
        id=row["id"],
        tenant_id=row["tenant_id"],
        task_id=row["task_id"],
        unit=MeterUnit(row["unit"]),
        quantity=row["quantity"],
        unit_price_micros=Decimal(row["unit_price_micros"]),
        price_version=row["price_version"],
        source=row["source"],
        trace_id=row["trace_id"],
        step_seq=row["step_seq"],
        day=row["day"],
        created_at=row["created_at"],
    )


__all__ = [
    "InMemoryMeterStore",
    "InMemoryQuotaCounter",
    "InMemoryTenantStore",
    "PostgresMeterReader",
    "PostgresMeterStore",
    "PostgresQuotaCounter",
    "PostgresTenantStore",
]
