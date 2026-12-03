"""Admission control: a quota breach rejects the task before it exists."""

from datetime import UTC, datetime

import pytest

from aegisloop.application.tasks import TaskService
from aegisloop.application.tenancy import QuotaService
from aegisloop.domain.models import utc_now
from aegisloop.domain.tenancy import (
    QuotaCounts,
    QuotaExceeded,
    QuotaSnapshot,
    Tenant,
    TenantQuota,
)
from aegisloop.infrastructure.persistence.in_memory import (
    InMemoryAttemptQueue,
    InMemoryEventStore,
    InMemoryTaskRepository,
)
from aegisloop.infrastructure.persistence.kernel import InMemoryTenantStore
from aegisloop.security.kernel import KernelContext


class FixedCounter:
    def __init__(self, counts: QuotaCounts) -> None:
        self._counts = counts

    async def counts(self, tenant_id: str, *, now: datetime) -> QuotaCounts:
        return self._counts


def identity() -> KernelContext:
    return KernelContext(
        subject="subject-a",
        tenant_id="tenant-a",
        user_id="user-a",
        scopes=frozenset({"tasks:write"}),
        session_id=None,
        policy_version="v1",
        trace_id="trace-abc",
    )


def test_snapshot_rejects_when_concurrency_is_full() -> None:
    snapshot = QuotaSnapshot(
        tenant=Tenant(id="tenant-a", name="A"),
        quota=TenantQuota(tenant_id="tenant-a", max_concurrent_tasks=2),
        concurrent_tasks=2,
        tasks_today=0,
        tokens_this_month=0,
        cost_micros_this_month=0,
    )
    with pytest.raises(QuotaExceeded) as excinfo:
        snapshot.check_admission()
    assert excinfo.value.limit_name == "max_concurrent_tasks"
    assert excinfo.value.code == "QUOTA_EXCEEDED"


def test_snapshot_rejects_cost_and_token_ceilings() -> None:
    quota = TenantQuota(tenant_id="t", max_tokens_per_month=100, max_cost_micros_per_month=10)
    tenant = Tenant(id="t", name="T")
    over_tokens = QuotaSnapshot(tenant, quota, 0, 0, 101, 0)
    over_cost = QuotaSnapshot(tenant, quota, 0, 0, 0, 11)
    for snapshot in (over_tokens, over_cost):
        with pytest.raises(QuotaExceeded):
            snapshot.check_admission()


def test_inactive_tenant_is_rejected() -> None:
    snapshot = QuotaSnapshot(
        tenant=Tenant(id="t", name="T", status="suspended"),
        quota=TenantQuota(tenant_id="t"),
        concurrent_tasks=0,
        tasks_today=0,
        tokens_this_month=0,
        cost_micros_this_month=0,
    )
    with pytest.raises(QuotaExceeded) as excinfo:
        snapshot.check_admission()
    assert excinfo.value.limit_name == "tenant_status"


async def test_quota_service_provisions_unknown_tenants_once() -> None:
    store = InMemoryTenantStore()
    service = QuotaService(store, FixedCounter(QuotaCounts()))
    snapshot = await service.snapshot(identity(), now=utc_now())
    assert snapshot.tenant.id == "tenant-a"
    assert await store.get_tenant("tenant-a") is not None
    assert await store.get_quota("tenant-a") is not None


async def test_create_task_is_rejected_without_side_effects() -> None:
    tasks = InMemoryTaskRepository()
    events = InMemoryEventStore()
    tenants = InMemoryTenantStore()
    await tenants.put_tenant(Tenant(id="tenant-a", name="A"))
    await tenants.put_quota(TenantQuota(tenant_id="tenant-a", max_concurrent_tasks=1))
    quota = QuotaService(tenants, FixedCounter(QuotaCounts(concurrent_tasks=1)))
    service = TaskService(tasks, events, attempts=InMemoryAttemptQueue(), quota=quota)

    with pytest.raises(QuotaExceeded):
        await service.create_task(
            identity(),
            goal="do something",
            client_request_id="req-1",
            harness_version="h1",
            model_config={"provider": "fake", "model": "fake"},
            budget={"max_tokens": 10},
        )

    concurrent, today = await tasks.count_for_tenant(
        "tenant-a", day_start=datetime(2026, 12, 3, tzinfo=UTC)
    )
    assert (concurrent, today) == (0, 0)
