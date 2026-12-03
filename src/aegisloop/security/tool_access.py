"""Visibility and authorization are two separate checks.

The planner only ever sees what the caller may use. That list is a convenience;
every call re-runs the same policy, so a hidden tool is also refused at invoke time.
"""

from aegisloop.application.ports import PolicyEngine
from aegisloop.domain.errors import Forbidden
from aegisloop.mcp.protocol import ToolDescriptor
from aegisloop.mcp.registry import describe_visible
from aegisloop.security.authz import Authorizer, AuthzAction, AuthzDecision
from aegisloop.security.identity import IdentityContext
from aegisloop.security.policy import DecisionKind, PolicyDecision, RiskLevel


class ToolAccessController:
    def __init__(self, policy: PolicyEngine, authorizer: Authorizer | None = None) -> None:
        self._policy = policy
        self._authorizer = authorizer

    def rbac_decision(self, identity: IdentityContext) -> AuthzDecision | None:
        if self._authorizer is None:
            return None
        return self._authorizer.authorize(
            identity,
            AuthzAction.TOOL_CALL,
            resource={"tenant_id": identity.tenant_id, "user_id": identity.user_id},
        )

    def _rbac_denied(self, identity: IdentityContext) -> bool:
        decision = self.rbac_decision(identity)
        return decision is not None and not decision.allowed

    def visible(
        self, identity: IdentityContext, tools: list[ToolDescriptor]
    ) -> list[ToolDescriptor]:
        if self._rbac_denied(identity):
            return []
        return describe_visible(tools, identity.scopes)

    def assess(
        self, identity: IdentityContext, tool: ToolDescriptor, *, tool_name: str = ""
    ) -> PolicyDecision:
        if self._rbac_denied(identity):
            return PolicyDecision(
                kind=DecisionKind.DENY,
                risk=RiskLevel.HIGH,
                reason="RBAC denied: tool:call requires owner or operator",
                policy_version="rbac-lite-v1",
            )
        assess = getattr(self._policy, "assess", None)
        if assess is None:  # a policy engine that only implements admission
            return PolicyDecision(kind=DecisionKind.ALLOW, risk=RiskLevel.LOW)
        return assess(
            identity,
            "tools:call",
            {
                "required_scope": tool.required_scope,
                "tenant_id": identity.tenant_id,
                "user_id": identity.user_id,
            },
            tool_name=tool_name or tool.name,
            declared_risk=tool.risk,
        )

    def authorize(self, identity: IdentityContext, tool: ToolDescriptor) -> AuthzDecision | None:
        decision = self.rbac_decision(identity)
        if decision is not None and not decision.allowed:
            raise Forbidden("AUTHZ_DENIED")
        allowed = self._policy.authorize(
            identity,
            "tools:call",
            {
                "required_scope": tool.required_scope,
                "tenant_id": identity.tenant_id,
                "user_id": identity.user_id,
            },
        )
        if not allowed:
            raise Forbidden(f"{tool.name} requires scope {tool.required_scope}")
        return decision
