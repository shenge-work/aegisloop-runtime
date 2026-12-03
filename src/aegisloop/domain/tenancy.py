"""Tenant and quota primitives.

Quotas gate admission (before a task exists), never execution. Budgets remain the
per-task limit enforced inside the loop. Keeping the two apart matters: a rejected
task must not consume a sequence number, an attempt, or a worker slot.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from aegisloop.domain.errors import DomainError


class QuotaExceeded(DomainError):
    """The tenant cannot start another task right now."""

    def __init__(self, limit_name: str, *, limit: int, used: int) -> None:
        super().__init__(f"{limit_name} quota exceeded: used {used} of {limit}")
        self.limit_name = limit_name
        self.limit = limit
        self.used = used

    @property
    def code(self) -> str:
        return "QUOTA_EXCEEDED"

    def as_payload(self) -> dict[str, Any]:
        return {"code": self.code, "limit": self.limit_name, "used": self.used}


@dataclass(frozen=True, slots=True)
class Tenant:
    id: str
    name: str
    plan: str = "dev"
    # shared-schema keeps one database; isolation is enforced by tenant_id checks.
    isolation_mode: str = "shared-schema"
    status: str = "active"
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass(frozen=True, slots=True)
class TenantQuota:
    tenant_id: str
    max_concurrent_tasks: int = 8
    max_tasks_per_day: int = 500
    max_tokens_per_month: int = 50_000_000
    max_cost_micros_per_month: int = 50_000_000  # 50 USD in micros


@dataclass(frozen=True, slots=True)
class QuotaCounts:
    """Raw counters read from persistence, before they are compared to a quota."""

    concurrent_tasks: int = 0
    tasks_today: int = 0
    tokens_this_month: int = 0
    cost_micros_this_month: int = 0


@dataclass(frozen=True, slots=True)
class QuotaSnapshot:
    """Admission inputs read at one point in time."""

    tenant: Tenant
    quota: TenantQuota
    concurrent_tasks: int
    tasks_today: int
    tokens_this_month: int
    cost_micros_this_month: int

    @property
    def tenant_id(self) -> str:
        return self.tenant.id

    def check_admission(self) -> None:
        if self.tenant.status != "active":
            raise QuotaExceeded("tenant_status", limit=1, used=0)
        if self.concurrent_tasks >= self.quota.max_concurrent_tasks:
            raise QuotaExceeded(
                "max_concurrent_tasks",
                limit=self.quota.max_concurrent_tasks,
                used=self.concurrent_tasks,
            )
        if self.tasks_today >= self.quota.max_tasks_per_day:
            raise QuotaExceeded(
                "max_tasks_per_day", limit=self.quota.max_tasks_per_day, used=self.tasks_today
            )
        if self.tokens_this_month >= self.quota.max_tokens_per_month:
            raise QuotaExceeded(
                "max_tokens_per_month",
                limit=self.quota.max_tokens_per_month,
                used=self.tokens_this_month,
            )
        if self.cost_micros_this_month >= self.quota.max_cost_micros_per_month:
            raise QuotaExceeded(
                "max_cost_micros_per_month",
                limit=self.quota.max_cost_micros_per_month,
                used=self.cost_micros_this_month,
            )


__all__ = ["QuotaCounts", "QuotaExceeded", "QuotaSnapshot", "Tenant", "TenantQuota"]
