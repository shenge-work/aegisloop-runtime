"""Admission control: quotas are checked before a task exists, never during execution."""

from datetime import datetime

from aegisloop.application.ports import QuotaCounter, TenantStore
from aegisloop.domain.errors import ResourceNotFound
from aegisloop.domain.models import utc_now
from aegisloop.domain.tenancy import QuotaSnapshot, Tenant, TenantQuota
from aegisloop.security.identity import IdentityContext


class QuotaService:
    def __init__(
        self,
        tenants: TenantStore,
        counter: QuotaCounter,
        *,
        auto_provision: bool = True,
        default_quota: TenantQuota | None = None,
    ) -> None:
        self._tenants = tenants
        self._counter = counter
        self._auto_provision = auto_provision
        self._default_quota = default_quota

    async def snapshot(
        self, identity: IdentityContext, *, now: datetime | None = None
    ) -> QuotaSnapshot:
        moment = now or utc_now()
        tenant = await self._tenants.get_tenant(identity.tenant_id)
        if tenant is None:
            if not self._auto_provision:
                raise ResourceNotFound("tenant")
            tenant = Tenant(id=identity.tenant_id, name=identity.tenant_id)
            await self._tenants.put_tenant(tenant)

        quota = await self._tenants.get_quota(tenant.id)
        if quota is None:
            quota = self._default_quota or TenantQuota(tenant_id=tenant.id)
            await self._tenants.put_quota(quota)

        counts = await self._counter.counts(tenant.id, now=moment)
        return QuotaSnapshot(
            tenant=tenant,
            quota=quota,
            concurrent_tasks=counts.concurrent_tasks,
            tasks_today=counts.tasks_today,
            tokens_this_month=counts.tokens_this_month,
            cost_micros_this_month=counts.cost_micros_this_month,
        )

    async def ensure_can_start(
        self, identity: IdentityContext, *, now: datetime | None = None
    ) -> QuotaSnapshot:
        snapshot = await self.snapshot(identity, now=now)
        snapshot.check_admission()
        return snapshot


__all__ = ["QuotaService"]
