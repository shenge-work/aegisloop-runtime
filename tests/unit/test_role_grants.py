"""Durable role grants feed a PDP snapshot without making authz async."""

import asyncio

import pytest

from aegisloop.application.roles import RoleGrantService
from aegisloop.domain.errors import Conflict, Forbidden, ResourceNotFound
from aegisloop.infrastructure.persistence.grants import InMemoryRoleGrantStore
from aegisloop.security.authz import Authorizer, AuthzAction, Role
from aegisloop.security.identity import IdentityContext


def _identity(user_id: str, *roles: Role, scopes: frozenset[str] = frozenset({"audit:read"})):
    return IdentityContext(
        subject=f"tenant-a/{user_id}",
        tenant_id="tenant-a",
        user_id=user_id,
        scopes=scopes,
        session_id=None,
        policy_version="test",
        roles=frozenset(role.value for role in roles),
    )


def test_grant_refresh_changes_effective_roles() -> None:
    store = InMemoryRoleGrantStore()
    service = RoleGrantService(store)
    authorizer = Authorizer("enforce")
    asyncio.run(
        service.grant(
            tenant_id="tenant-a",
            subject="tenant-a/user-b",
            role="operator",
            actor=_identity("admin", Role.OWNER),
        )
    )
    asyncio.run(service.refresh(authorizer))
    user_b = _identity("user-b")
    assert authorizer.effective_roles(user_b) == frozenset({Role.OPERATOR, Role.VIEWER})
    assert authorizer.authorize(user_b, AuthzAction.TASK_CREATE).allowed
    assert not authorizer.authorize(user_b, AuthzAction.APPROVAL_DECIDE).allowed


def test_revoke_removes_the_grant_and_unknown_role_is_rejected() -> None:
    store = InMemoryRoleGrantStore()
    service = RoleGrantService(store)
    owner = _identity("admin", Role.OWNER)
    with pytest.raises(Conflict):
        asyncio.run(service.grant(tenant_id="tenant-a", subject="u", role="root", actor=owner))
    asyncio.run(service.grant(tenant_id="tenant-a", subject="u", role="viewer", actor=owner))
    assert len(asyncio.run(store.list_grants("tenant-a"))) == 1
    asyncio.run(service.revoke(tenant_id="tenant-a", subject="u", role="viewer", actor=owner))
    assert asyncio.run(store.list_grants("tenant-a")) == []
    with pytest.raises(ResourceNotFound):
        asyncio.run(service.revoke(tenant_id="tenant-a", subject="u", role="viewer", actor=owner))


def test_cross_tenant_grant_is_forbidden() -> None:
    service = RoleGrantService(InMemoryRoleGrantStore())
    owner = IdentityContext(
        "tenant-a/admin",
        "tenant-a",
        "admin",
        frozenset({"audit:read"}),
        None,
        "test",
        frozenset({"owner"}),
    )
    with pytest.raises(Forbidden):
        asyncio.run(service.grant(tenant_id="tenant-b", subject="u", role="viewer", actor=owner))
    with pytest.raises(Forbidden):
        asyncio.run(
            service.list(tenant_id="tenant-a", subject=None, actor=_identity("viewer", Role.VIEWER))
        )
