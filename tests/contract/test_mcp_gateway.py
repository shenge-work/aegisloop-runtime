"""MCP gateway: pinned definitions, schema validation, and scope on the call path."""

import pytest

from aegisloop.application.tool_executor import ToolExecutor
from aegisloop.domain.errors import Conflict, Forbidden, ResourceNotFound
from aegisloop.infrastructure.persistence.governance import InMemoryAuditStore
from aegisloop.infrastructure.persistence.tool_calls import InMemoryToolInvocationStore
from aegisloop.mcp.gateway import McpGateway, ToolInvocationError
from aegisloop.mcp.protocol import ToolDescriptor
from aegisloop.mcp.registry import LocalMcpServer, McpRegistry, tools_checksum
from aegisloop.security.identity import IdentityContext
from aegisloop.security.policy import DefaultPolicyEngine
from aegisloop.security.tool_access import ToolAccessController
from aegisloop.tools.gateway import build_idempotency_key


def _server(version: str = "1.0.0") -> LocalMcpServer:
    server = LocalMcpServer(
        "docs",
        version,
        [
            ToolDescriptor(
                name="search",
                description="search the knowledge base",
                required_scope="docs:read",
                input_schema={
                    "type": "object",
                    "required": ["query"],
                    "properties": {"query": {"type": "string", "minLength": 1}},
                    "additionalProperties": False,
                },
            ),
            ToolDescriptor(name="write", description="write a doc", required_scope="docs:write"),
        ],
    )
    server.register_handler("search", lambda args: _echo(args))
    server.register_handler("write", lambda args: _echo(args))
    return server


async def _echo(args):
    return {"arguments": args}


def _identity(*scopes: str) -> IdentityContext:
    return IdentityContext("user-a", "tenant-a", "user-a", frozenset(scopes), None, "v1")


def _gateway(server: LocalMcpServer, audit: InMemoryAuditStore | None = None) -> McpGateway:
    registry = McpRegistry()
    registry.register(server)
    return McpGateway(
        registry,
        ToolAccessController(DefaultPolicyEngine()),
        ToolExecutor(InMemoryToolInvocationStore()),
        audit,
    )


async def test_tools_list_and_call_work_over_the_local_transport() -> None:
    server = _server()
    registry = McpRegistry()
    checksum = registry.register(server)

    assert checksum == tools_checksum(server.tools)
    listed = await server.handle(type("R", (), {"method": "tools/list", "params": {}, "id": 1})())
    assert {tool["name"] for tool in listed.result["tools"]} == {"search", "write"}

    gateway = McpGateway(
        registry,
        ToolAccessController(DefaultPolicyEngine()),
        ToolExecutor(InMemoryToolInvocationStore()),
    )
    result = await gateway.invoke(
        _identity("docs:read"),
        "docs",
        "search",
        {"query": "replay"},
        build_idempotency_key("tenant-a", "task-1", 1, "search"),
    )
    assert result["content"][0]["json"]["arguments"] == {"query": "replay"}


async def test_unregistered_version_is_refused() -> None:
    registry = McpRegistry()
    registry.register(_server("1.0.0"))
    with pytest.raises(ResourceNotFound):
        registry.resolve("docs", "2.0.0")


async def test_tool_list_is_pinned_by_checksum() -> None:
    registry = McpRegistry()
    server = _server()
    registry.register(server)

    server.tools.append(ToolDescriptor(name="delete", required_scope="docs:write"))
    with pytest.raises(Conflict):
        registry.resolve("docs")

    with pytest.raises(Conflict):
        McpRegistry().register(_server(), "sha256:" + "0" * 64)


async def test_invalid_arguments_are_blocked_before_the_tool_runs() -> None:
    gateway = _gateway(_server())
    key = build_idempotency_key("tenant-a", "task-1", 2, "search")
    with pytest.raises(ToolInvocationError):
        await gateway.invoke(_identity("docs:read"), "docs", "search", {"query": ""}, key)
    with pytest.raises(ToolInvocationError):
        await gateway.invoke(_identity("docs:read"), "docs", "search", {"q": "x"}, key)


async def test_second_call_with_the_same_key_reads_the_cache() -> None:
    gateway = _gateway(_server())
    key = build_idempotency_key("tenant-a", "task-1", 3, "write")
    first = await gateway.invoke(_identity("docs:write"), "docs", "write", {"text": "a"}, key)
    second = await gateway.invoke(_identity("docs:write"), "docs", "write", {"text": "a"}, key)
    assert first == second


async def test_hidden_tool_is_refused_at_invoke_time() -> None:
    gateway = _gateway(_server())
    assert [tool["name"] for tool in gateway.visible_tools(_identity("docs:read"), "docs")] == [
        "search"
    ]

    key = build_idempotency_key("tenant-a", "task-1", 4, "write")
    with pytest.raises(Forbidden):
        await gateway.invoke(_identity("docs:read"), "docs", "write", {"text": "a"}, key)


async def test_denied_tool_call_is_audited_with_policy_version() -> None:
    audit = InMemoryAuditStore()
    gateway = _gateway(_server(), audit)
    key = build_idempotency_key("tenant-a", "task-1", 5, "write")

    with pytest.raises(Forbidden):
        await gateway.invoke(_identity("docs:read"), "docs", "write", {"text": "a"}, key)

    entries = await audit.list_for("tenant-a", "user-a")
    assert len(entries) == 1
    assert entries[0].decision == "deny"
    assert entries[0].policy_version == "v1"
    assert entries[0].trace_id == key


async def test_allowed_tool_call_is_audited() -> None:
    audit = InMemoryAuditStore()
    gateway = _gateway(_server(), audit)
    key = build_idempotency_key("tenant-a", "task-1", 6, "search")

    await gateway.invoke(_identity("docs:read"), "docs", "search", {"query": "audit"}, key)

    entries = await audit.list_for("tenant-a", "user-a")
    assert len(entries) == 1
    assert entries[0].action == "tool:search"
    assert entries[0].decision == "allow"
    assert entries[0].trace_id == key


async def test_shadow_mode_logs_the_denied_policy_result_but_runs_the_tool() -> None:
    from aegisloop.security.authz import Authorizer

    audit = InMemoryAuditStore()
    registry = McpRegistry()
    registry.register(_server())
    gateway = McpGateway(
        registry,
        ToolAccessController(DefaultPolicyEngine(), authorizer=Authorizer("shadow")),
        ToolExecutor(InMemoryToolInvocationStore()),
        audit,
    )
    key = build_idempotency_key("tenant-a", "task-1", 7, "search")

    result = await gateway.invoke(
        _identity("docs:read"), "docs", "search", {"query": "shadow"}, key
    )
    assert result["content"][0]["json"]["arguments"] == {"query": "shadow"}
    entries = await audit.list_for("tenant-a", "user-a")
    assert entries[0].decision == "deny"
    assert entries[0].reason == "no_role"
