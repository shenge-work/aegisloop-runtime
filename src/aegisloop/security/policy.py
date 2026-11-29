from aegisloop.security.identity import IdentityContext


class DefaultPolicyEngine:
    """Default-deny scope and ownership policy."""

    def authorize(self, identity: IdentityContext, action: str, resource: dict) -> bool:
        required_scope = resource.get("required_scope")
        if not required_scope or required_scope not in identity.scopes:
            return False
        tenant_id = resource.get("tenant_id")
        user_id = resource.get("user_id")
        return bool(tenant_id and user_id and identity.owns(tenant_id, user_id) and action)
