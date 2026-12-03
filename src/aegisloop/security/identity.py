from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class IdentityContext:
    subject: str
    tenant_id: str
    user_id: str
    scopes: frozenset[str]
    session_id: str | None
    policy_version: str
    roles: frozenset[str] = frozenset()

    def owns(self, tenant_id: str, user_id: str) -> bool:
        return self.tenant_id == tenant_id and self.user_id == user_id
