"""A local MCP server and a registry that pins every tool definition by checksum.

The point of this module is not to speak the full MCP wire protocol. It is to keep
the registry contract honest: a server answers `tools/list` and `tools/call`, its
tool list is hashed at registration, and a later mutation of the list is refused.
"""

import hashlib
import json
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

import jsonschema
from jsonschema import ValidationError

from aegisloop.domain.errors import Conflict, Forbidden, ResourceNotFound
from aegisloop.mcp.protocol import JsonRpcError, JsonRpcRequest, JsonRpcResponse, ToolDescriptor

ToolHandler = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


class McpServerLike(Protocol):
    name: str
    version: str
    tools: list[ToolDescriptor]

    def descriptor(self, tool_name: str) -> ToolDescriptor: ...

    async def handle(self, request: JsonRpcRequest) -> JsonRpcResponse: ...


def tools_checksum(tools: list[ToolDescriptor]) -> str:
    canonical = json.dumps(
        [tool.model_dump(mode="json", by_alias=True) for tool in tools],
        sort_keys=True,
        separators=(",", ":"),
    )
    return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()


class LocalMcpServer:
    """An in-process server: same request shape as MCP, no network dependency."""

    def __init__(self, name: str, version: str, tools: list[ToolDescriptor]) -> None:
        self.name = name
        self.version = version
        self.tools = tools
        self._handlers: dict[str, ToolHandler] = {}
        for tool in tools:
            jsonschema.Draft202012Validator.check_schema(tool.input_schema)

    def register_handler(self, tool_name: str, handler: ToolHandler) -> None:
        if tool_name not in {tool.name for tool in self.tools}:
            raise ResourceNotFound(f"tool {tool_name} is not declared by {self.name}")
        self._handlers[tool_name] = handler

    def descriptor(self, tool_name: str) -> ToolDescriptor:
        for tool in self.tools:
            if tool.name == tool_name:
                return tool
        raise ResourceNotFound(tool_name)

    async def handle(self, request: JsonRpcRequest) -> JsonRpcResponse:
        if request.method == "tools/list":
            return JsonRpcResponse(
                id=request.id,
                result={"tools": [tool.model_dump(mode="json") for tool in self.tools]},
            )
        if request.method == "tools/call":
            name = request.params.get("name")
            arguments = request.params.get("arguments") or {}
            try:
                descriptor = self.descriptor(name)
            except ResourceNotFound:
                return JsonRpcResponse(
                    id=request.id, error=JsonRpcError(code=-32602, message="unknown tool")
                )
            try:
                jsonschema.validate(arguments, descriptor.input_schema)
            except ValidationError as exc:
                return JsonRpcResponse(
                    id=request.id,
                    error=JsonRpcError(code=-32602, message=f"invalid arguments: {exc.message}"),
                )
            handler = self._handlers.get(name)
            if handler is None:
                return JsonRpcResponse(
                    id=request.id, error=JsonRpcError(code=-32000, message="no handler")
                )
            payload = await handler(arguments)
            return JsonRpcResponse(
                id=request.id, result={"content": [{"type": "json", "json": payload}]}
            )
        return JsonRpcResponse(
            id=request.id,
            error=JsonRpcError(code=-32601, message=f"method {request.method} not found"),
        )


class McpRegistry:
    def __init__(self) -> None:
        self._servers: dict[tuple[str, str], McpServerLike] = {}
        self._checksums: dict[tuple[str, str], str] = {}
        self._latest: dict[str, str] = {}

    def register(self, server: McpServerLike, checksum: str | None = None) -> str:
        key = (server.name, server.version)
        actual = tools_checksum(server.tools)
        if checksum is not None and checksum != actual:
            raise Conflict(f"checksum mismatch for {server.name} {server.version}")
        self._servers[key] = server
        self._checksums[key] = actual
        self._latest[server.name] = server.version
        return actual

    def checksum_of(self, name: str, version: str | None = None) -> str:
        key = (name, version or self._latest[name])
        return self._checksums[key]

    def resolve(self, name: str, version: str | None = None) -> McpServerLike:
        key = (name, version or self._latest.get(name, ""))
        server = self._servers.get(key)
        if server is None:
            raise ResourceNotFound(f"{name}@{version or 'latest'} is not registered")
        if tools_checksum(server.tools) != self._checksums[key]:
            raise Conflict(f"{name}@{server.version} tool list changed after registration")
        return server

    def versions(self, name: str) -> list[str]:
        return sorted(version for server, version in self._servers if server == name)

    def latest_servers(self) -> list[McpServerLike]:
        """Every registered name at its latest version, in registration order."""

        return [
            self._servers[(name, version)]
            for name, version in self._latest.items()
            if (name, version) in self._servers
        ]


def describe_visible(
    tools: list[ToolDescriptor], allowed_scopes: frozenset[str]
) -> list[ToolDescriptor]:
    """Planner-facing view. Hiding a tool is a UX decision, never the authorization one."""
    return [tool for tool in tools if tool.required_scope in allowed_scopes]


__all__ = [
    "Forbidden",
    "LocalMcpServer",
    "McpRegistry",
    "McpServerLike",
    "ToolDescriptor",
    "describe_visible",
    "tools_checksum",
]
