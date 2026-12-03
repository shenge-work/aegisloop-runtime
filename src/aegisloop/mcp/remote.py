"""Remote MCP transport: JSON-RPC over HTTP with the same pinning contract.

A remote server is mounted behind the same `handle` shape as a local one, so the
gateway, checksum pinning and authorization path are unchanged. The transport adds
three things the local server does not need: a network timeout, a bearer token and
a re-check of `tools/list` before every call (a remote tool list can drift after
registration, and a drifted server must not be trusted silently).
"""

import json
from typing import Any

import httpx

from aegisloop.domain.errors import Conflict, DomainError, ResourceNotFound
from aegisloop.mcp.protocol import JsonRpcError, JsonRpcRequest, JsonRpcResponse, ToolDescriptor
from aegisloop.mcp.registry import McpRegistry, tools_checksum

DEFAULT_REQUIRED_SCOPE = "tools:call"
DEFAULT_RISK = "medium"
LIST_CHANGED_CODE = -32001
TRANSPORT_CODE = -32000


class RemoteTransportError(DomainError):
    pass


def _descriptor(raw: dict[str, Any]) -> ToolDescriptor:
    if not isinstance(raw, dict) or not raw.get("name"):
        raise RemoteTransportError("remote tool descriptor has no name")
    return ToolDescriptor(
        name=raw["name"],
        description=raw.get("description", ""),
        input_schema=raw.get("inputSchema") or raw.get("input_schema") or {"type": "object"},
        required_scope=(
            raw.get("requiredScope") or raw.get("required_scope") or DEFAULT_REQUIRED_SCOPE
        ),
        risk=raw.get("risk") or DEFAULT_RISK,
    )


def _normalize_result(result: dict[str, Any]) -> dict[str, Any]:
    structured = result.get("structuredContent")
    if isinstance(structured, dict):
        return structured
    content = result.get("content")
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict) and isinstance(item.get("json"), dict):
                return item["json"]
    return result


class RemoteMcpServer:
    def __init__(
        self,
        name: str,
        version: str,
        endpoint: str,
        *,
        client: httpx.AsyncClient,
        token: str | None = None,
        checksum: str | None = None,
    ) -> None:
        self.name = name
        self.version = version
        self.endpoint = endpoint
        self.tools: list[ToolDescriptor] = []
        self.checksum = checksum or ""
        self._client = client
        self._token = token
        self._next_id = 0

    @classmethod
    async def discover(
        cls,
        name: str,
        version: str,
        endpoint: str,
        *,
        client: httpx.AsyncClient,
        token: str | None = None,
    ) -> "RemoteMcpServer":
        server = cls(name, version, endpoint, client=client, token=token)
        tools = await server._fetch_tools()
        server.tools = tools
        server.checksum = tools_checksum(tools)
        return server

    def descriptor(self, tool_name: str) -> ToolDescriptor:
        for tool in self.tools:
            if tool.name == tool_name:
                return tool
        raise ResourceNotFound(tool_name)

    async def handle(self, request: JsonRpcRequest) -> JsonRpcResponse:
        if request.method == "tools/list":
            try:
                return JsonRpcResponse(
                    id=request.id,
                    result={
                        "tools": [
                            tool.model_dump(mode="json") for tool in await self._fetch_tools()
                        ]
                    },
                )
            except RemoteTransportError as exc:
                return JsonRpcResponse(
                    id=request.id, error=JsonRpcError(code=TRANSPORT_CODE, message=str(exc))
                )
        if request.method != "tools/call":
            return JsonRpcResponse(
                id=request.id,
                error=JsonRpcError(code=-32601, message=f"method {request.method} not found"),
            )

        try:
            current = await self._fetch_tools()
        except RemoteTransportError as exc:
            return JsonRpcResponse(
                id=request.id, error=JsonRpcError(code=TRANSPORT_CODE, message=str(exc))
            )
        if tools_checksum(current) != self.checksum:
            return JsonRpcResponse(
                id=request.id,
                error=JsonRpcError(
                    code=LIST_CHANGED_CODE,
                    message=f"{self.name}@{self.version} tool list changed after registration",
                ),
            )
        self.tools = current

        key = str(request.params.get("idempotency_key", request.id or ""))
        params = {
            "name": request.params.get("name"),
            "arguments": request.params.get("arguments") or {},
            "_meta": {"idempotencyKey": key},
        }
        try:
            response = await self._post(
                JsonRpcRequest(method="tools/call", params=params, id=request.id or key),
                idempotency_key=key,
            )
        except RemoteTransportError as exc:
            return JsonRpcResponse(
                id=request.id, error=JsonRpcError(code=TRANSPORT_CODE, message=str(exc))
            )
        if response.error is not None:
            return response
        response.result = _normalize_result(response.result or {})
        return response

    async def _fetch_tools(self) -> list[ToolDescriptor]:
        response = await self._post(
            JsonRpcRequest(method="tools/list", params={}, id=self._new_id()), idempotency_key=None
        )
        if response.error is not None:
            raise RemoteTransportError(f"tools/list failed: {response.error.message}")
        raw_tools = (response.result or {}).get("tools")
        if not isinstance(raw_tools, list) or not raw_tools:
            raise RemoteTransportError(f"{self.name} returned no tools")
        return [_descriptor(raw) for raw in raw_tools]

    async def _post(
        self, request: JsonRpcRequest, *, idempotency_key: str | None
    ) -> JsonRpcResponse:
        headers = {"content-type": "application/json"}
        if self._token:
            headers["authorization"] = f"Bearer {self._token}"
        if idempotency_key:
            headers["idempotency-key"] = idempotency_key
        try:
            response = await self._client.post(
                self.endpoint,
                content=request.model_dump_json(),
                headers=headers,
            )
        except httpx.HTTPError as exc:
            raise RemoteTransportError(f"{self.name} transport failed: {exc}") from exc
        if response.status_code >= 400:
            raise RemoteTransportError(
                f"{self.name} returned HTTP {response.status_code}: {response.text[:200]}"
            )
        try:
            payload = json.loads(response.text)
            return JsonRpcResponse.model_validate(payload)
        except (ValueError, TypeError) as exc:
            raise RemoteTransportError(f"{self.name} returned malformed JSON-RPC") from exc

    def _new_id(self) -> str:
        self._next_id += 1
        return f"{self.name}-{self._next_id}"


async def register_remote_servers(
    registry: McpRegistry,
    specs: str,
    client: httpx.AsyncClient,
) -> list[str]:
    """Mount remote servers from a JSON array of {name, version, url, token?}."""

    if not specs.strip():
        return []
    try:
        entries = json.loads(specs)
    except ValueError as exc:
        raise Conflict("remote_mcp_servers is not valid JSON") from exc
    if not isinstance(entries, list):
        raise Conflict("remote_mcp_servers must be a JSON array")
    mounted: list[str] = []
    for entry in entries:
        if not isinstance(entry, dict) or not entry.get("name") or not entry.get("url"):
            raise Conflict("each remote MCP entry needs name and url")
        server = await RemoteMcpServer.discover(
            str(entry["name"]),
            str(entry.get("version") or "1"),
            str(entry["url"]),
            client=client,
            token=entry.get("token"),
        )
        registry.register(server, checksum=server.checksum)
        mounted.append(f"{server.name}@{server.version}")
    return mounted


__all__ = [
    "RemoteMcpServer",
    "RemoteTransportError",
    "register_remote_servers",
]
