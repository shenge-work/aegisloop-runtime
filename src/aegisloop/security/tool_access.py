"""Visibility and authorization are two separate checks.

The planner only ever sees what the caller may use. That list is a convenience;
every call re-runs the same policy, so a hidden tool is also refused at invoke time.
"""

from aegisloop.application.ports import PolicyEngine
from aegisloop.domain.errors import Forbidden
from aegisloop.mcp.protocol import ToolDescriptor
from aegisloop.mcp.registry import describe_visible
from aegisloop.security.identity import IdentityContext


class ToolAccessController:
    def __init__(self, policy: PolicyEngine) -> None:
        self._policy = policy

    def visible(
        self, identity: IdentityContext, tools: list[ToolDescriptor]
    ) -> list[ToolDescriptor]:
        return describe_visible(tools, identity.scopes)

    def authorize(self, identity: IdentityContext, tool: ToolDescriptor) -> None:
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
