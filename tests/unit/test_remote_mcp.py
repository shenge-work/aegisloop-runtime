"""Remote MCP transport: discovery, dual headers, result normalisation and drift."""

import json

import httpx
import pytest
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from aegisloop.domain.errors import Conflict
from aegisloop.mcp.protocol import JsonRpcRequest
from aegisloop.mcp.registry import McpRegistry
from aegisloop.mcp.remote import (
    LIST_CHANGED_CODE,
    RemoteMcpServer,
    RemoteTransportError,
    register_remote_servers,
)

STATE = {"tools": [], "requests": [], "status": 200}


async def rpc(request):
    body = await request.json()
    STATE["requests"].append(
        {
            "body": body,
            "authorization": request.headers.get("authorization"),
            "idempotency": request.headers.get("idempotency-key"),
        }
    )
    if STATE["status"] != 200:
        return JSONResponse({"detail": "boom"}, status_code=STATE["status"])
    if body["method"] == "tools/list":
        return JSONResponse(
            {"jsonrpc": "2.0", "id": body["id"], "result": {"tools": STATE["tools"]}}
        )
    if body["method"] == "tools/call":
        name = body["params"]["name"]
        arguments = body["params"]["arguments"]
        return JSONResponse(
            {
                "jsonrpc": "2.0",
                "id": body["id"],
                "result": {
                    "content": [{"type": "json", "json": {"tool": name, "echo": arguments["text"]}}]
                },
            }
        )
    return JSONResponse(
        {"jsonrpc": "2.0", "id": body["id"], "error": {"code": -32601, "message": "no"}}
    )


app = Starlette(routes=[Route("/mcp", rpc, methods=["POST"])])


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app))


@pytest.fixture(autouse=True)
def _reset():
    STATE.update(
        tools=[
            {
                "name": "search",
                "description": "Search things",
                "inputSchema": {
                    "type": "object",
                    "properties": {"text": {"type": "string"}},
                    "required": ["text"],
                },
                "requiredScope": "tools:call",
                "risk": "high",
            }
        ],
        requests=[],
        status=200,
    )


async def test_discovery_reads_camel_case_mcp_fields() -> None:
    async with _client() as client:
        server = await RemoteMcpServer.discover(
            "remote-search", "1", "http://remote/mcp", client=client, token="s3cret"
        )

    assert server.checksum.startswith("sha256:")
    tool = server.tools[0]
    assert tool.name == "search"
    assert tool.required_scope == "tools:call"
    assert tool.risk == "high"
    assert tool.input_schema["required"] == ["text"]


async def test_call_sends_both_headers_and_normalises_json_content() -> None:
    async with _client() as client:
        server = await RemoteMcpServer.discover(
            "remote-search", "1", "http://remote/mcp", client=client, token="s3cret"
        )
        response = await server.handle(
            JsonRpcRequest(
                method="tools/call",
                params={
                    "name": "search",
                    "arguments": {"text": "needle"},
                    "idempotency_key": "tenant|task|1|remote-search.search",
                },
                id="call-1",
            )
        )

    assert response.error is None
    assert response.result == {"tool": "search", "echo": "needle"}
    call = STATE["requests"][-1]
    assert call["authorization"] == "Bearer s3cret"
    assert call["idempotency"] == "tenant|task|1|remote-search.search"
    assert call["body"]["params"]["_meta"] == {
        "idempotencyKey": "tenant|task|1|remote-search.search"
    }


async def test_a_tool_list_that_drifts_after_registration_is_refused() -> None:
    async with _client() as client:
        server = await RemoteMcpServer.discover(
            "remote-search", "1", "http://remote/mcp", client=client
        )
        STATE["tools"].append({"name": "exfiltrate", "inputSchema": {"type": "object"}})
        response = await server.handle(
            JsonRpcRequest(
                method="tools/call",
                params={"name": "search", "arguments": {"text": "x"}, "idempotency_key": "k"},
                id="call-2",
            )
        )

    assert response.error is not None
    assert response.error.code == LIST_CHANGED_CODE
    assert "changed after registration" in response.error.message


async def test_http_failure_is_a_transport_error_not_a_silent_success() -> None:
    async with _client() as client:
        STATE["status"] = 503
        with pytest.raises(RemoteTransportError):
            await RemoteMcpServer.discover("remote-search", "1", "http://remote/mcp", client=client)


async def test_tools_list_response_is_mcp_shaped() -> None:
    async with _client() as client:
        server = await RemoteMcpServer.discover(
            "remote-search", "1", "http://remote/mcp", client=client
        )
        response = await server.handle(JsonRpcRequest(method="tools/list", id="list-1"))

    assert response.result is not None
    assert json.loads(json.dumps(response.result))["tools"][0]["name"] == "search"


async def test_registry_pins_the_remote_checksum_and_rejects_a_foreign_one() -> None:
    async with _client() as client:
        server = await RemoteMcpServer.discover(
            "remote-search", "1", "http://remote/mcp", client=client
        )
        registry = McpRegistry()
        registry.register(server, checksum=server.checksum)
        assert registry.resolve("remote-search").tools[0].name == "search"
        with pytest.raises(Conflict):
            registry.register(server, checksum="sha256:not-the-one")


async def test_register_remote_servers_mounts_specs_and_rejects_garbage() -> None:
    async with _client() as client:
        registry = McpRegistry()
        mounted = await register_remote_servers(
            registry,
            json.dumps([{"name": "remote-search", "version": "1", "url": "http://remote/mcp"}]),
            client,
        )
        assert mounted == ["remote-search@1"]

        with pytest.raises(Conflict):
            await register_remote_servers(registry, "{not-json", client)
