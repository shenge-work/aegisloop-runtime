"""Persisted tenant role grants and the PDP snapshot they feed."""

from collections.abc import Mapping
from datetime import UTC, datetime

from aegisloop.domain.errors import Conflict, Forbidden, ResourceNotFound
from aegisloop.domain.roles import RoleGrant
from aegisloop.security.authz import Authorizer, Role
from aegisloop.security.identity import IdentityContext

MANAGE_SCOPE = "audit:read"


class RoleGrantService:
    def __init__(
        self,
        store,
        *,
        base_map: Mapping[str, Mapping[str, frozenset[Role]]] | None = None,
    ) -> None:
        self.store = store
        self.base_map = {tenant: dict(subjects) for tenant, subjects in (base_map or {}).items()}

    async def grant(
        self, *, tenant_id: str, subject: str, role: str, actor: IdentityContext
    ) -> RoleGrant:
        self._require_owner(actor)
        if actor.tenant_id != tenant_id:
            raise Forbidden("cross-tenant role grant is not allowed")
        try:
            parsed = Role(role)
        except ValueError as exc:
            raise Conflict(f"unknown role: {role}") from exc
        grant = RoleGrant(
            tenant_id=tenant_id,
            subject=subject,
            role=parsed.value,
            granted_by=actor.subject,
            created_at=datetime.now(UTC),
        )
        await self.store.grant(grant)
        return grant

    async def revoke(
        self,
        *,
        tenant_id: str,
        subject: str,
        role: str,
        actor: IdentityContext,
    ) -> None:
        self._require_owner(actor)
        if actor.tenant_id != tenant_id:
            raise Forbidden("cross-tenant role revoke is not allowed")
        if not await self.store.revoke(tenant_id, subject, role):
            raise ResourceNotFound("role grant not found")

    async def list(self, *, tenant_id: str, subject: str | None, actor: IdentityContext):
        self._require_reader(actor)
        if actor.tenant_id != tenant_id and Role.OWNER not in _roles(actor):
            raise Forbidden("cross-tenant role listing is not allowed")
        return await self.store.list_grants(tenant_id, subject)

    async def refresh(self, authorizer: Authorizer) -> dict[str, dict[str, frozenset[Role]]]:
        grants = await self.store.all_grants()
        mapping: dict[str, dict[str, frozenset[Role]]] = {
            tenant: dict(subjects) for tenant, subjects in self.base_map.items()
        }
        for grant in grants:
            existing = set(mapping.get(grant.tenant_id, {}).get(grant.subject, frozenset()))
            existing.add(Role(grant.role))
            mapping.setdefault(grant.tenant_id, {})[grant.subject] = frozenset(existing)
        authorizer.replace_tenant_role_map(mapping)
        return mapping

    def _require_owner(self, actor: IdentityContext) -> None:
        if Role.OWNER not in _roles(actor) or MANAGE_SCOPE not in actor.scopes:
            raise Forbidden("AUTHZ_DENIED")

    def _require_reader(self, actor: IdentityContext) -> None:
        if not (_roles(actor) & {Role.OWNER, Role.AUDITOR}) or MANAGE_SCOPE not in actor.scopes:
            raise Forbidden("AUTHZ_DENIED")


def _roles(identity: IdentityContext) -> frozenset[Role]:
    valid = {role.value for role in Role}
    return frozenset(Role(value) for value in identity.roles if value in valid)


__all__ = ["MANAGE_SCOPE", "RoleGrantService"]
