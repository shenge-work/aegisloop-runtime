"""Tool dispatch: resolve a name, derive a stable key, go through the gateway.

The dispatcher adds no authorization of its own. It relies on the gateway, so a
hidden tool is also refused at call time, and every denial is audited where the
decision is actually made.

Bindings can be fixed (tests, single-server workers) or derived per caller from the
registry, so the planner's tool list is always the caller's visible set.
"""

from dataclasses import dataclass
from typing import Any

from aegisloop.domain.errors import ResourceNotFound
from aegisloop.domain.redaction import set_redacted_attribute
from aegisloop.harness.context import ToolBinding
from aegisloop.mcp.gateway import McpGateway
from aegisloop.mcp.registry import McpRegistry
from aegisloop.observability.telemetry import Telemetry
from aegisloop.security.identity import IdentityContext
from aegisloop.security.policy import PolicyDecision
from aegisloop.security.tool_access import ToolAccessController
from aegisloop.tools.gateway import build_idempotency_key


@dataclass(frozen=True, slots=True)
class DispatchResult:
    tool: ToolBinding
    result: dict[str, Any]
    idempotency_key: str


class ToolDispatcher:
    def __init__(
        self,
        gateway: McpGateway,
        bindings: list[ToolBinding] | None = None,
        *,
        registry: McpRegistry | None = None,
        access: ToolAccessController | None = None,
        telemetry: Telemetry | None = None,
    ) -> None:
        self._gateway = gateway
        self._bindings = list(bindings or [])
        self._registry = registry
        self._access = access
        self._telemetry = telemetry or Telemetry()
        if (registry is None) != (access is None):
            raise ValueError("registry and access must be provided together")

    def bindings_for(self, identity: IdentityContext) -> list[ToolBinding]:
        if self._registry is not None and self._access is not None:
            return bindings_from_registry(self._registry, self._access, identity)
        return list(self._bindings)

    def assess_for(
        self, identity: IdentityContext, name: str
    ) -> tuple[ToolBinding, PolicyDecision]:
        binding = self.resolve_for(identity, name)
        if binding is None:
            raise ResourceNotFound(f"tool {name} is not available")
        descriptor = self._descriptor(binding)
        return binding, self._access.assess(identity, descriptor, tool_name=binding.name)

    def _descriptor(self, binding: ToolBinding):
        if self._registry is not None:
            server = self._registry.resolve(binding.server, binding.version or None)
            return server.descriptor(binding.tool)
        from aegisloop.mcp.protocol import ToolDescriptor

        return ToolDescriptor(
            name=binding.tool,
            description=binding.description,
            input_schema=binding.input_schema,
            required_scope=binding.required_scope or "tools:call",
            risk=binding.risk,
        )

    def resolve_for(self, identity: IdentityContext, name: str) -> ToolBinding | None:
        bindings = self.bindings_for(identity)
        exact = [binding for binding in bindings if binding.name == name]
        if exact:
            return exact[0]
        short = [binding for binding in bindings if binding.tool == name]
        if len(short) == 1:
            return short[0]
        return None

    async def dispatch(
        self,
        identity: IdentityContext,
        *,
        task_id: str,
        step_seq: int,
        name: str,
        arguments: dict[str, Any],
    ) -> DispatchResult:
        binding = self.resolve_for(identity, name)
        if binding is None:
            raise ResourceNotFound(f"tool {name} is not available")

        key = build_idempotency_key(identity.tenant_id, task_id, step_seq, binding.name)
        with self._telemetry.tool_span(
            identity, task_id=task_id, step_seq=step_seq, name=binding.name
        ) as span:
            result = await self._gateway.invoke(
                identity,
                binding.server,
                binding.tool,
                arguments,
                key,
                version=binding.version or None,
            )
            set_redacted_attribute(span, "aegisloop.outcome", "ok")
        return DispatchResult(tool=binding, result=result, idempotency_key=key)


def bindings_from_registry(
    registry: McpRegistry,
    access: ToolAccessController,
    identity: IdentityContext,
    *,
    servers: list[str] | None = None,
) -> list[ToolBinding]:
    """Project only the tools this identity may see, pinned to registered versions."""

    bindings: list[ToolBinding] = []
    for server in registry.latest_servers():
        if servers is not None and server.name not in servers:
            continue
        for tool in access.visible(identity, server.tools):
            bindings.append(
                ToolBinding(
                    server=server.name,
                    tool=tool.name,
                    description=tool.description,
                    input_schema=tool.input_schema,
                    version=server.version,
                    risk=tool.risk,
                    required_scope=tool.required_scope,
                    checksum=registry.checksum_of(server.name, server.version),
                )
            )
    return bindings


__all__ = ["DispatchResult", "ToolDispatcher", "bindings_from_registry"]
