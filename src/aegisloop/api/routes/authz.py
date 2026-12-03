"""Authorization introspection: role catalogue and the caller's effective grants."""

from typing import Annotated

from fastapi import APIRouter, Depends

from aegisloop.api.dependencies import get_audit_store, get_authorizer, get_kernel_context
from aegisloop.application.ports import AuditStore
from aegisloop.domain.audit import AuditEntry
from aegisloop.domain.errors import Forbidden
from aegisloop.security.authz import Authorizer, AuthzAction, role_catalog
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
                trace_id=identity.trace_id,
            )
        )
    if not decision.allowed:
        raise Forbidden("AUTHZ_DENIED")
    return {"policy_version": authorizer.policy_version, "roles": role_catalog()}


__all__ = ["router"]
