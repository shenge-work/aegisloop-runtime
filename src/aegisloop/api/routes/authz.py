"""Authorization introspection: role catalogue and the caller's effective grants."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from aegisloop.api.dependencies import (
    get_audit_store,
    get_authorizer,
    get_identity,
    get_kernel_context,
    get_role_grant_service,
)
from aegisloop.api.schemas import RoleGrantRequest, RoleGrantResponse
from aegisloop.application.ports import AuditStore
from aegisloop.application.roles import RoleGrantService
from aegisloop.domain.audit import AuditEntry
from aegisloop.domain.errors import Forbidden
from aegisloop.security.authz import Authorizer, AuthzAction, role_catalog
from aegisloop.security.identity import IdentityContext
from aegisloop.security.kernel import KernelContext

router = APIRouter(prefix="/v1/authz", tags=["authz"])

AUDIT_READ = "audit:read"


@router.get("/me")
async def whoami(
    identity: Annotated[KernelContext, Depends(get_kernel_context)],
    authorizer: Annotated[Authorizer, Depends(get_authorizer)],
) -> dict:
    """The caller's direct and inherited roles.

    Reading this never grants anything; it only explains what the PDP already
    decided. Tenant grants are resolved server-side and merged into ``effective``.
    """

    effective = authorizer.effective_roles(identity)
    actions = authorizer.allowed_actions(identity)
    return {
        "subject": identity.subject,
        "tenant_id": identity.tenant_id,
        "policy_version": authorizer.policy_version,
        "mode": authorizer.mode,
        "direct_roles": sorted(identity.roles),
        "effective_roles": sorted(role.value for role in effective),
        "actions": sorted(action.value for action in actions),
    }


@router.get("/roles")
async def list_roles(
    identity: Annotated[KernelContext, Depends(get_kernel_context)],
    authorizer: Annotated[Authorizer, Depends(get_authorizer)],
    audit: Annotated[AuditStore, Depends(get_audit_store)],
) -> dict:
    """Role catalogue for owners and auditors.

    This is an introspection surface, not a grant mutation API. Tenant grants stay
    in configuration so a read endpoint can never silently widen access.
    """

    if AUDIT_READ not in identity.scopes:
        raise Forbidden(f"scope {AUDIT_READ} is required")
    decision = authorizer.authorize(identity, AuthzAction.AUDIT_READ)
    if not decision.policy_allowed or decision.shadow:
        await audit.append(
            AuditEntry(
                tenant_id=identity.tenant_id,
                user_id=identity.user_id,
                actor_subject=identity.subject,
                action=AuthzAction.AUDIT_READ.value,
                resource_type="authz",
                resource_id="roles",
                decision=decision.audit_decision,
                reason=decision.audit_reason,
                policy_version=decision.policy_version,
                trace_id="",
            )
        )
    if not decision.allowed:
        raise Forbidden("AUTHZ_DENIED")
    return {"policy_version": authorizer.policy_version, "roles": role_catalog()}


__all__ = ["router"]


@router.get("/grants/{tenant_id}")
async def list_grants(
    tenant_id: str,
    identity: Annotated[IdentityContext, Depends(get_identity)],
    service: Annotated[RoleGrantService, Depends(get_role_grant_service)],
    subject: str | None = Query(default=None, max_length=200),
) -> dict:
    grants = await service.list(tenant_id=tenant_id, subject=subject, actor=identity)
    return {
        "tenant_id": tenant_id,
        "grants": [RoleGrantResponse.from_domain(grant).model_dump() for grant in grants],
    }


@router.post("/grants", response_model=RoleGrantResponse, status_code=status.HTTP_201_CREATED)
async def grant_role(
    body: RoleGrantRequest,
    identity: Annotated[IdentityContext, Depends(get_identity)],
    service: Annotated[RoleGrantService, Depends(get_role_grant_service)],
    authorizer: Annotated[Authorizer, Depends(get_authorizer)],
    audit: Annotated[AuditStore, Depends(get_audit_store)],
) -> RoleGrantResponse:
    grant = await service.grant(
        tenant_id=body.tenant_id,
        subject=body.subject,
        role=body.role,
        actor=identity,
    )
    await service.refresh(authorizer)
    await _audit_role_change(
        audit,
        identity,
        action="role:grant",
        resource_id=f"{body.subject}:{body.role}",
        decision="allow",
        reason="granted",
    )
    return RoleGrantResponse.from_domain(grant)


@router.delete("/grants/{tenant_id}/{role}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_role(
    tenant_id: str,
    role: str,
    identity: Annotated[IdentityContext, Depends(get_identity)],
    service: Annotated[RoleGrantService, Depends(get_role_grant_service)],
    authorizer: Annotated[Authorizer, Depends(get_authorizer)],
    audit: Annotated[AuditStore, Depends(get_audit_store)],
    subject: str = Query(min_length=1, max_length=200),
) -> None:
    await service.revoke(tenant_id=tenant_id, subject=subject, role=role, actor=identity)
    await service.refresh(authorizer)
    await _audit_role_change(
        audit,
        identity,
        action="role:revoke",
        resource_id=f"{subject}:{role}",
        decision="allow",
        reason="revoked",
    )


async def _audit_role_change(
    audit: AuditStore,
    identity: IdentityContext,
    *,
    action: str,
    resource_id: str,
    decision: str,
    reason: str,
) -> None:
    await audit.append(
        AuditEntry(
            tenant_id=identity.tenant_id,
            user_id=identity.user_id,
            actor_subject=identity.subject,
            action=action,
            resource_type="authz_grant",
            resource_id=resource_id,
            decision=decision,
            reason=reason,
            policy_version="rbac-lite-v1",
            trace_id="",
        )
    )
