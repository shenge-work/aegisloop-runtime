"""RBAC-lite policy decision point.

The model never appears here. A decision is a pure function of the authenticated
identity, the action, the resource, the fixed role matrix, and (optionally) a
tenant-scoped grant from configuration. Denials are explicit; there is no
"unknown means allow".
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from aegisloop.security.identity import IdentityContext

AUTHZ_POLICY_VERSION = "rbac-lite-v1"


class Role(StrEnum):
    OWNER = "owner"
    OPERATOR = "operator"
    APPROVER = "approver"
    VIEWER = "viewer"
    AUDITOR = "auditor"


class AuthzAction(StrEnum):
    TASK_CREATE = "task:create"
    TASK_READ = "task:read"
    TASK_CANCEL = "task:cancel"
    TOOL_CALL = "tool:call"
    APPROVAL_DECIDE = "approval:decide"
    AUDIT_READ = "audit:read"
    ARTIFACT_READ = "artifact:read"


_MATRIX: dict[Role, frozenset[AuthzAction]] = {
    Role.OWNER: frozenset(AuthzAction),
    Role.OPERATOR: frozenset(
        {
            AuthzAction.TASK_CREATE,
            AuthzAction.TASK_READ,
            AuthzAction.TASK_CANCEL,
            AuthzAction.TOOL_CALL,
            AuthzAction.ARTIFACT_READ,
        }
    ),
    Role.APPROVER: frozenset(
        {
            AuthzAction.TASK_READ,
            AuthzAction.APPROVAL_DECIDE,
            AuthzAction.AUDIT_READ,
        }
    ),
    Role.VIEWER: frozenset({AuthzAction.TASK_READ, AuthzAction.ARTIFACT_READ}),
    Role.AUDITOR: frozenset(
        {
            AuthzAction.TASK_READ,
            AuthzAction.AUDIT_READ,
            AuthzAction.ARTIFACT_READ,
        }
    ),
}

# Inherited roles expand the principal's role set before the action matrix is
# consulted. The fixed matrix already makes these grants idempotent; keeping the
# graph explicit means a future role can inherit without widening the matrix.
_ROLE_INHERITS: dict[Role, frozenset[Role]] = {
    Role.OWNER: frozenset({Role.OPERATOR, Role.APPROVER, Role.VIEWER, Role.AUDITOR}),
    Role.OPERATOR: frozenset({Role.VIEWER}),
    Role.APPROVER: frozenset(),
    Role.VIEWER: frozenset(),
    Role.AUDITOR: frozenset({Role.VIEWER}),
}

_OWNERSHIP_ACTIONS = frozenset(
    {
        AuthzAction.TASK_READ,
        AuthzAction.TASK_CANCEL,
        AuthzAction.TOOL_CALL,
        AuthzAction.ARTIFACT_READ,
    }
)
_TENANT_WIDE_READERS = frozenset({Role.APPROVER, Role.AUDITOR})


@dataclass(frozen=True, slots=True)
class AuthzDecision:
    allowed: bool
    action: AuthzAction
    reason_code: str
    policy_version: str = AUTHZ_POLICY_VERSION
    shadow: bool = False
    policy_allowed: bool = True
    policy_reason: str = "allowed"

    @property
    def audit_decision(self) -> str:
        """What the audit chain records.

        In shadow mode ``allowed`` is forced true so traffic keeps moving, but the
        underlying policy result still belongs in the audit chain.
        """

        return "allow" if self.policy_allowed else "deny"

    @property
    def audit_reason(self) -> str:
        return self.policy_reason if self.shadow else self.reason_code


def parse_role_map(raw: str) -> dict[str, frozenset[Role]]:
    """Parse ``{"subject": ["owner", ...]}``. Invalid JSON fails closed."""

    if not raw.strip():
        return {}
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("AUTHZ_ROLE_MAP must be valid JSON") from exc
    if not isinstance(payload, dict):
        raise ValueError("AUTHZ_ROLE_MAP must be an object")
    mapping: dict[str, frozenset[Role]] = {}
    for subject, values in payload.items():
        if not isinstance(subject, str) or not isinstance(values, list):
            raise ValueError("AUTHZ_ROLE_MAP values must be role arrays")
        try:
            mapping[subject] = frozenset(Role(str(value)) for value in values)
        except ValueError as exc:
            raise ValueError(f"unknown role for {subject}") from exc
    return mapping


def parse_tenant_role_map(raw: str) -> dict[str, dict[str, frozenset[Role]]]:
    """Parse ``{"tenant": {"subject": ["operator"]}}``.

    ``*`` is accepted as a subject wildcard for every principal in that tenant.
    """

    if not raw.strip():
        return {}
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("AUTHZ_TENANT_ROLE_MAP must be valid JSON") from exc
    if not isinstance(payload, dict):
        raise ValueError("AUTHZ_TENANT_ROLE_MAP must be an object")
    mapping: dict[str, dict[str, frozenset[Role]]] = {}
    for tenant_id, subjects in payload.items():
        if not isinstance(tenant_id, str) or not tenant_id or not isinstance(subjects, dict):
            raise ValueError("AUTHZ_TENANT_ROLE_MAP values must be subject objects")
        grants: dict[str, frozenset[Role]] = {}
        for subject, values in subjects.items():
            if not isinstance(subject, str) or not isinstance(values, list):
                raise ValueError("tenant grants must map subject to role arrays")
            try:
                grants[subject] = frozenset(Role(str(value)) for value in values)
            except ValueError as exc:
                raise ValueError(f"unknown role for tenant {tenant_id}/{subject}") from exc
        mapping[tenant_id] = grants
    return mapping


def parse_group_role_map(raw: str) -> dict[str, frozenset[Role]]:
    """Parse an OIDC group mapping ``{"group-a": ["operator"]}``."""

    if not raw.strip():
        return {}
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("AUTHZ_GROUP_ROLE_MAP must be valid JSON") from exc
    if not isinstance(payload, dict):
        raise ValueError("AUTHZ_GROUP_ROLE_MAP must be an object")
    mapping: dict[str, frozenset[Role]] = {}
    for group, values in payload.items():
        if not isinstance(group, str) or not isinstance(values, list):
            raise ValueError("AUTHZ_GROUP_ROLE_MAP values must be role arrays")
        try:
            mapping[group] = frozenset(Role(str(value)) for value in values)
        except ValueError as exc:
            raise ValueError(f"unknown role for group {group}") from exc
    return mapping


def roles_from_claims(subject: str, claims: Any, role_map: Mapping[str, frozenset[Role]]):
    if isinstance(claims, str):
        claims = claims.split()
    roles = frozenset(
        Role(str(value)) for value in (claims or []) if str(value) in {role.value for role in Role}
    )
    if roles:
        return roles
    return frozenset(role_map.get(subject, ()))


def roles_from_groups(groups: Any, group_map: Mapping[str, frozenset[Role]]) -> frozenset[Role]:
    if isinstance(groups, str):
        groups = groups.split()
    mapped: set[Role] = set()
    for group in groups or ():
        mapped.update(group_map.get(str(group), ()))
    return frozenset(mapped)


def expand_roles(roles: frozenset[Role]) -> frozenset[Role]:
    """Apply the role inheritance graph; cycles are impossible in the fixed map."""

    expanded = set(roles)
    frontier = set(roles)
    while frontier:
        role = frontier.pop()
        for inherited in _ROLE_INHERITS.get(role, ()):
            if inherited not in expanded:
                expanded.add(inherited)
                frontier.add(inherited)
    return frozenset(expanded)


def actions_for_roles(roles: frozenset[Role]) -> frozenset[AuthzAction]:
    effective = expand_roles(roles)
    return frozenset(action for role in effective for action in _MATRIX[role])


def role_catalog() -> list[dict[str, Any]]:
    """Static, serialisable description of the role model for management UIs."""

    return [
        {
            "role": role.value,
            "inherits": sorted(item.value for item in _ROLE_INHERITS[role]),
            "actions": sorted(action.value for action in _MATRIX[role]),
        }
        for role in Role
    ]


class Authorizer:
    def __init__(
        self,
        mode: str = "enforce",
        *,
        policy_version: str = AUTHZ_POLICY_VERSION,
        tenant_role_map: Mapping[str, Mapping[str, frozenset[Role]]] | None = None,
    ) -> None:
        if mode not in {"enforce", "shadow"}:
            raise ValueError("AUTHZ_MODE must be enforce or shadow")
        self.mode = mode
        self.policy_version = policy_version
        self._tenant_role_map = tenant_role_map or {}

    def replace_tenant_role_map(
        self, tenant_role_map: Mapping[str, Mapping[str, frozenset[Role]]]
    ) -> None:
        """Swap the tenant grant snapshot.

        Authorization itself stays synchronous; callers refresh this map after a
        durable grant write or at process start.
        """

        self._tenant_role_map = {
            tenant: dict(subjects) for tenant, subjects in tenant_role_map.items()
        }

    def effective_roles(self, identity: IdentityContext) -> frozenset[Role]:
        base = {Role(value) for value in identity.roles if value in {role.value for role in Role}}
        tenant = self._tenant_role_map.get(identity.tenant_id, {})
        for subject in (identity.subject, identity.user_id, "*"):
            base.update(tenant.get(subject, ()))
        return expand_roles(frozenset(base))

    def allowed_actions(self, identity: IdentityContext) -> frozenset[AuthzAction]:
        return actions_for_roles(self.effective_roles(identity))

    def authorize(
        self,
        identity: IdentityContext,
        action: AuthzAction,
        *,
        resource: Mapping[str, Any] | None = None,
    ) -> AuthzDecision:
        raw = self._evaluate(identity, action, resource)
        if self.mode == "shadow":
            return AuthzDecision(
                allowed=True,
                action=action,
                reason_code="shadow",
                policy_version=self.policy_version,
                shadow=True,
                policy_allowed=raw.allowed,
                policy_reason=raw.reason_code,
            )
        return raw

    def _evaluate(
        self,
        identity: IdentityContext,
        action: AuthzAction,
        resource: Mapping[str, Any] | None,
    ) -> AuthzDecision:
        if not identity.tenant_id or not identity.user_id:
            return self._deny(action, "no_principal")
        roles = self.effective_roles(identity)
        if not roles:
            return self._deny(action, "no_role")
        if not any(action in _MATRIX[role] for role in roles):
            return self._deny(action, "action_not_permitted")
        resource = resource or {}
        tenant_id = str(resource.get("tenant_id") or "")
        if tenant_id and tenant_id != identity.tenant_id:
            return self._deny(action, "tenant_mismatch")
        if action is AuthzAction.APPROVAL_DECIDE:
            creator = str(resource.get("creator_id") or resource.get("user_id") or "")
            if creator and creator == identity.user_id:
                return self._deny(action, "separation_of_duties")
            return self._allow(action)
        if action in _OWNERSHIP_ACTIONS:
            owner_user = str(resource.get("user_id") or "")
            tenant_wide = self._tenant_wide(roles, action)
            if owner_user and not tenant_wide and not identity.owns(identity.tenant_id, owner_user):
                return self._deny(action, "not_resource_owner")
        return self._allow(action)

    @staticmethod
    def _tenant_wide(roles: frozenset[Role], action: AuthzAction) -> bool:
        return action in {AuthzAction.TASK_READ, AuthzAction.ARTIFACT_READ} and bool(
            roles & _TENANT_WIDE_READERS
        )

    def _allow(self, action: AuthzAction) -> AuthzDecision:
        return AuthzDecision(True, action, "allowed", self.policy_version, policy_reason="allowed")

    def _deny(self, action: AuthzAction, reason: str) -> AuthzDecision:
        return AuthzDecision(
            False,
            action,
            reason,
            self.policy_version,
            policy_allowed=False,
            policy_reason=reason,
        )


__all__ = [
    "AUTHZ_POLICY_VERSION",
    "AuthzAction",
    "AuthzDecision",
    "Authorizer",
    "Role",
    "actions_for_roles",
    "expand_roles",
    "parse_group_role_map",
    "parse_role_map",
    "parse_tenant_role_map",
    "role_catalog",
    "roles_from_claims",
    "roles_from_groups",
]
