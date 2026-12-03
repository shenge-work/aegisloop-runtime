"""The single door between a plan step and an MCP tool.

Every call resolves a pinned server version, re-checks the scope, validates the
arguments against the registered schema, and then goes through the idempotency
layer from D4.
"""

import jsonschema
from jsonschema import ValidationError

from aegisloop.application.ports import AuditStore
from aegisloop.application.tool_executor import ToolExecutor
from aegisloop.domain.audit import AuditEntry
from aegisloop.domain.errors import DomainError, Forbidden
from aegisloop.mcp.protocol import JsonRpcRequest
from aegisloop.mcp.registry import McpRegistry
from aegisloop.security.identity import IdentityContext
from aegisloop.security.tool_access import ToolAccessController


class ToolInvocationError(DomainError):
    pass


class McpGateway:
    def __init__(
        self,
        registry: McpRegistry,
        access: ToolAccessController,
        executor: ToolExecutor,
        audit: AuditStore | None = None,
    ) -> None:
        self._registry = registry
        self._access = access
        self._executor = executor
        self._audit = audit

    def visible_tools(self, identity: IdentityContext, server_name: str) -> list[dict]:
        server = self._registry.resolve(server_name)
        return [
            tool.model_dump(mode="json") for tool in self._access.visible(identity, server.tools)
        ]

    async def invoke(
        self,
        identity: IdentityContext,
        server_name: str,
        tool_name: str,
        arguments: dict,
        idempotency_key: str,
        *,
        version: str | None = None,
    ) -> dict:
        server = self._registry.resolve(server_name, version)
        tool = server.descriptor(tool_name)
        trace_id = getattr(identity, "trace_id", "") or str(idempotency_key)
        try:
            decision = self._access.authorize(identity, tool)
        except Forbidden as exc:
            await self._record_decision(identity, tool_name, trace_id, "deny", str(exc))
            raise
        try:
            jsonschema.validate(arguments, tool.input_schema)
        except ValidationError as exc:
            raise ToolInvocationError(f"invalid arguments for {tool_name}: {exc.message}") from exc

        await self._record_decision(
            identity,
            tool_name,
            trace_id,
            decision.audit_decision if decision is not None else "allow",
            decision.audit_reason if decision is not None else "scope_and_policy_allow",
            policy_version=decision.policy_version if decision is not None else None,
        )

        async def call(request: dict, key: str) -> dict:
            response = await server.handle(
                JsonRpcRequest(
                    method="tools/call",
                    params={"name": tool_name, "arguments": arguments, "idempotency_key": key},
                    id=key,
                )
            )
            if response.error is not None:
                raise ToolInvocationError(response.error.message)
            return response.result or {}

        request = {
            "server": server_name,
            "version": server.version,
            "tool": tool_name,
            "arguments": arguments,
        }
        return await self._executor.execute(idempotency_key, request, call)

    async def _record_decision(
        self,
        identity: IdentityContext,
        tool_name: str,
        trace_id: str,
        decision: str,
        reason: str,
        *,
        policy_version: str | None = None,
    ) -> None:
        if self._audit is None:
            return
        await self._audit.append(
            AuditEntry(
                tenant_id=identity.tenant_id,
                user_id=identity.user_id,
                actor_subject=identity.subject,
                action=f"tool:{tool_name}",
                resource_type="tool",
                resource_id=tool_name,
                decision=decision,
                reason=reason,
                policy_version=policy_version or identity.policy_version,
                trace_id=trace_id,
            )
        )


__all__ = ["Forbidden", "McpGateway", "ToolInvocationError"]
