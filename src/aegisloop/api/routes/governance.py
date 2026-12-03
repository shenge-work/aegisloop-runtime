"""Governance surface: tenant registry, usage ledger, and verifiable audit.

Every endpoint checks scope and tenant ownership. Tenant ids never come from the
caller's body for read paths; they come from the verified kernel context.
"""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from aegisloop.api.dependencies import (
    get_audit_store,
    get_authorizer,
    get_kernel_context,
    get_meter_reader,
    get_tenant_store,
)
from aegisloop.api.schemas import (
    AuditEntryResponse,
    AuditVerificationResponse,
    QuotaUpdateRequest,
    TenantCreateRequest,
    TenantResponse,
    UsageResponse,
)
from aegisloop.application.ports import AuditStore, TenantStore, UsageReader
from aegisloop.domain.audit import AuditEntry
from aegisloop.domain.errors import Conflict, DomainError, Forbidden, ResourceNotFound
from aegisloop.domain.models import utc_now
from aegisloop.domain.tenancy import Tenant, TenantQuota
from aegisloop.security.authz import Authorizer, AuthzAction
from aegisloop.security.kernel import KernelContext

router = APIRouter(tags=["governance"])

USAGE_READ = "usage:read"
AUDIT_READ = "audit:read"
TENANT_READ = "tenants:read"
TENANT_ADMIN = "tenants:admin"


def _require(identity: KernelContext, scope: str) -> None:
    if scope not in identity.scopes:
        raise Forbidden(f"scope {scope} is required")


async def _require_rbac(
    identity: KernelContext,
    authorizer: Authorizer,
    action: AuthzAction,
    audit: AuditStore | None = None,
) -> None:
    decision = authorizer.authorize(identity, action)
    if audit is not None and (not decision.policy_allowed or decision.shadow):
        await audit.append(
            AuditEntry(
                tenant_id=identity.tenant_id,
                user_id=identity.user_id,
                actor_subject=identity.subject,
                action=action.value,
                resource_type=action.value.split(":", 1)[0],
                resource_id="",
                decision=decision.audit_decision,
                reason=decision.audit_reason,
                policy_version=decision.policy_version,
                trace_id=identity.trace_id,
            )
        )
    if not decision.allowed:
        raise Forbidden("AUTHZ_DENIED")


def _within_tenant(identity: KernelContext, tenant_id: str) -> None:
    if identity.tenant_id != tenant_id:
        raise Forbidden("tenant does not match the verified identity")


@router.get("/v1/usage", response_model=UsageResponse)
async def get_usage(
    identity: Annotated[KernelContext, Depends(get_kernel_context)],
    reader: Annotated[UsageReader, Depends(get_meter_reader)],
    tenant_id: Annotated[str | None, Query()] = None,
    since: Annotated[date | None, Query()] = None,
    until: Annotated[date | None, Query()] = None,
) -> UsageResponse:
    _require(identity, USAGE_READ)
    target = tenant_id or identity.tenant_id
    _within_tenant(identity, target)
    if since is not None and until is not None and since > until:
        raise DomainError("since must not be after until")

    now = utc_now()
    start = since or date(now.year, now.month, 1)
    summary = await reader.summary(target, since=start, until=until)
    return UsageResponse(
        tenant_id=target,
        since=start.isoformat(),
        until=until.isoformat() if until else None,
        input_tokens=summary.input_tokens,
        output_tokens=summary.output_tokens,
        total_tokens=summary.total_tokens,
        tool_calls=summary.tool_calls,
        storage_bytes=summary.storage_bytes,
        wall_ms=summary.wall_ms,
        cost_micros=summary.cost_micros,
    )


@router.post("/v1/tenants", response_model=TenantResponse, status_code=201)
async def create_tenant(
    body: TenantCreateRequest,
    identity: Annotated[KernelContext, Depends(get_kernel_context)],
    tenants: Annotated[TenantStore, Depends(get_tenant_store)],
    audit: Annotated[AuditStore, Depends(get_audit_store)],
) -> TenantResponse:
    _require(identity, TENANT_ADMIN)
    if await tenants.get_tenant(body.id) is not None:
        raise Conflict("tenant already exists")

    tenant = Tenant(
        id=body.id,
        name=body.name,
        plan=body.plan,
        isolation_mode=body.isolation_mode,
    )
    quota = TenantQuota(
        tenant_id=body.id,
        max_concurrent_tasks=body.quota.max_concurrent_tasks,
        max_tasks_per_day=body.quota.max_tasks_per_day,
        max_tokens_per_month=body.quota.max_tokens_per_month,
        max_cost_micros_per_month=body.quota.max_cost_micros_per_month,
    )
    await tenants.put_tenant(tenant)
    await tenants.put_quota(quota)
    await audit.append(
        AuditEntry(
            tenant_id=identity.tenant_id,
            user_id=identity.user_id,
            actor_subject=identity.subject,
            action="tenant.create",
            resource_type="tenant",
            resource_id=tenant.id,
            decision="allow",
            policy_version=identity.policy_version,
            trace_id=identity.trace_id,
            reason=f"plan={tenant.plan}",
        )
    )
    return TenantResponse.from_domain(tenant, quota)


@router.get("/v1/tenants/{tenant_id}", response_model=TenantResponse)
async def get_tenant(
    tenant_id: str,
    identity: Annotated[KernelContext, Depends(get_kernel_context)],
    tenants: Annotated[TenantStore, Depends(get_tenant_store)],
) -> TenantResponse:
    _require(identity, TENANT_READ)
    if TENANT_ADMIN not in identity.scopes:
        _within_tenant(identity, tenant_id)
    tenant = await tenants.get_tenant(tenant_id)
    if tenant is None:
        raise ResourceNotFound("tenant")
    quota = await tenants.get_quota(tenant_id)
    if quota is None:
        quota = TenantQuota(tenant_id=tenant_id)
    return TenantResponse.from_domain(tenant, quota)


@router.put("/v1/tenants/{tenant_id}/quota", response_model=TenantResponse)
async def update_quota(
    tenant_id: str,
    body: QuotaUpdateRequest,
    identity: Annotated[KernelContext, Depends(get_kernel_context)],
    tenants: Annotated[TenantStore, Depends(get_tenant_store)],
    audit: Annotated[AuditStore, Depends(get_audit_store)],
) -> TenantResponse:
    _require(identity, TENANT_ADMIN)
    tenant = await tenants.get_tenant(tenant_id)
    if tenant is None:
        raise ResourceNotFound("tenant")
    previous = await tenants.get_quota(tenant_id)
    quota = TenantQuota(
        tenant_id=tenant_id,
        max_concurrent_tasks=body.quota.max_concurrent_tasks,
        max_tasks_per_day=body.quota.max_tasks_per_day,
        max_tokens_per_month=body.quota.max_tokens_per_month,
        max_cost_micros_per_month=body.quota.max_cost_micros_per_month,
    )
    await tenants.put_quota(quota)
    await audit.append(
        AuditEntry(
            tenant_id=identity.tenant_id,
            user_id=identity.user_id,
            actor_subject=identity.subject,
            action="tenant.quota_update",
            resource_type="tenant_quota",
            resource_id=tenant_id,
            decision="allow",
            policy_version=identity.policy_version,
            trace_id=identity.trace_id,
            reason=f"before={_quota_token(previous)} after={_quota_token(quota)}",
        )
    )
    return TenantResponse.from_domain(tenant, quota)


@router.get("/v1/audit", response_model=list[AuditEntryResponse])
async def list_audit(
    identity: Annotated[KernelContext, Depends(get_kernel_context)],
    audit: Annotated[AuditStore, Depends(get_audit_store)],
    authorizer: Annotated[Authorizer, Depends(get_authorizer)],
    tenant_id: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    from_seq: Annotated[int, Query(ge=0)] = 0,
) -> list[AuditEntryResponse]:
    _require(identity, AUDIT_READ)
    await _require_rbac(identity, authorizer, AuthzAction.AUDIT_READ, audit)
    target = tenant_id or identity.tenant_id
    _within_tenant(identity, target)
    rows = await audit.list_for_tenant(target, limit=limit, from_seq=from_seq)
    return [AuditEntryResponse.from_domain(row) for row in rows]


@router.get("/v1/audit/verify", response_model=AuditVerificationResponse)
async def verify_audit(
    identity: Annotated[KernelContext, Depends(get_kernel_context)],
    audit: Annotated[AuditStore, Depends(get_audit_store)],
    authorizer: Annotated[Authorizer, Depends(get_authorizer)],
    tenant_id: Annotated[str | None, Query()] = None,
) -> AuditVerificationResponse:
    _require(identity, AUDIT_READ)
    await _require_rbac(identity, authorizer, AuthzAction.AUDIT_READ, audit)
    target = tenant_id or identity.tenant_id
    _within_tenant(identity, target)
    result = await audit.verify_chain(target)
    return AuditVerificationResponse(
        tenant_id=result.tenant_id,
        checked=result.checked,
        ok=result.ok,
        broken_at_seq=result.broken_at_seq,
        reason=result.reason,
        unchained_entries=result.unchained_entries,
    )


def _quota_token(quota: TenantQuota | None) -> str:
    if quota is None:
        return "none"
    return (
        f"{quota.max_concurrent_tasks}/{quota.max_tasks_per_day}/"
        f"{quota.max_tokens_per_month}/{quota.max_cost_micros_per_month}"
    )
