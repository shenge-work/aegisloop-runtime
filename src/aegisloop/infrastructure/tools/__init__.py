"""Built-in runtime tools: small, safe, idempotent capabilities a worker can actually call.

They exist so the harness has a real end-to-end path without an external dependency.
`echo` is the canonical smoke test: it proves the model can choose a tool, the
gateway can authorize it, the executor can record it, and the observation can come
back into the next prompt.
"""

from pathlib import Path
from typing import Any

from aegisloop.domain.models import utc_now
from aegisloop.infrastructure.tools.files import DEFAULT_MAX_BYTES, build_file_tools
from aegisloop.mcp.protocol import ToolDescriptor
from aegisloop.mcp.registry import LocalMcpServer, McpRegistry

ECHO_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"text": {"type": "string", "maxLength": 4000}},
    "required": ["text"],
    "additionalProperties": False,
}

NOW_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {},
    "additionalProperties": False,
}


def build_default_registry(
    file_root: Path | None = None,
    file_max_bytes: int = DEFAULT_MAX_BYTES,
    *,
    workspace_layout: bool = False,
) -> McpRegistry:
    registry = McpRegistry()
    file_tools, file_descriptors, file_handlers = build_file_tools(
        file_root or Path.cwd(), file_max_bytes, workspace_layout=workspace_layout
    )
    server = LocalMcpServer(
        "runtime",
        "1",
        [
            ToolDescriptor(
                name="echo",
                description="Echo text back. Use it to confirm a tool round-trip.",
                input_schema=ECHO_SCHEMA,
                required_scope="tools:call",
            ),
            ToolDescriptor(
                name="now",
                description="Return the current UTC time in ISO-8601.",
                input_schema=NOW_SCHEMA,
                required_scope="tools:call",
            ),
            *(ToolDescriptor(**descriptor) for descriptor in file_descriptors),
        ],
    )

    async def echo(arguments: dict[str, Any]) -> dict[str, Any]:
        return {"text": arguments["text"], "length": len(arguments["text"])}

    async def now(_arguments: dict[str, Any]) -> dict[str, Any]:
        return {"utc": utc_now().isoformat()}

    server.register_handler("echo", echo)
    server.register_handler("now", now)
    for name, handler in file_handlers.items():
        server.register_handler(name, handler)
    registry.register(server)
    return registry


__all__ = ["build_default_registry", "ECHO_SCHEMA", "NOW_SCHEMA"]
