from aegisloop.security.identity import IdentityContext
from aegisloop.security.policy import DefaultPolicyEngine


def test_policy_allows_scope_and_owner() -> None:
    identity = IdentityContext(
        "subject", "tenant-a", "user-a", frozenset({"tasks:write"}), None, "v1"
    )
    resource = {"required_scope": "tasks:write", "tenant_id": "tenant-a", "user_id": "user-a"}
    assert DefaultPolicyEngine().authorize(identity, "task:cancel", resource)


def test_policy_denies_cross_user_access() -> None:
    identity = IdentityContext(
        "subject", "tenant-a", "user-a", frozenset({"tasks:write"}), None, "v1"
    )
    resource = {"required_scope": "tasks:write", "tenant_id": "tenant-a", "user_id": "user-b"}
    assert not DefaultPolicyEngine().authorize(identity, "task:cancel", resource)


def test_policy_denies_missing_scope() -> None:
    identity = IdentityContext("subject", "tenant-a", "user-a", frozenset(), None, "v1")
    resource = {"required_scope": "tasks:write", "tenant_id": "tenant-a", "user_id": "user-a"}
    assert not DefaultPolicyEngine().authorize(identity, "task:cancel", resource)
