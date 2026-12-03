"""One generic research task: no brand, no customer, no private data."""

import hashlib
import json
from typing import Any

from aegisloop.infrastructure.artifacts import ArtifactStore
from aegisloop.mcp.gateway import McpGateway
from aegisloop.mcp.protocol import ToolDescriptor
from aegisloop.mcp.registry import LocalMcpServer
from aegisloop.security.identity import IdentityContext
from aegisloop.security.policy import DefaultPolicyEngine
from aegisloop.security.tool_access import ToolAccessController

TENANT = "demo-tenant"
ANALYST = "demo-analyst"
REVIEWER = "demo-reviewer"
GOAL = "Compile a cited briefing on crash-safe agent execution"
HARNESS = "demo-v1"
SERVER = "research-lab"

DOCUMENTS = (
    {
        "id": "doc-recovery",
        "title": "Event-sourced recovery",
        "snippet": "Committing one step before the next makes replay the recovery plan.",
    },
    {
        "id": "doc-fencing",
        "title": "Lease fencing",
        "snippet": "A worker that lost its lease must be unable to append.",
    },
)

REPORT = """# Crash-safe execution briefing

- [doc-recovery] Committing one step before the next makes replay the recovery plan.
- [doc-fencing] A worker that lost its lease must be unable to append.
"""


def analyst(scopes: frozenset[str] | None = None) -> IdentityContext:
    return IdentityContext(
        subject=f"{TENANT}/{ANALYST}",
        tenant_id=TENANT,
        user_id=ANALYST,
        scopes=scopes or frozenset({"tools:call", "tools:write", "memory:read", "memory:write"}),
        session_id=None,
        policy_version="demo-policy-v1",
    )


def reviewer() -> IdentityContext:
    return IdentityContext(
        subject=f"{TENANT}/{REVIEWER}",
        tenant_id=TENANT,
        user_id=REVIEWER,
        scopes=frozenset({"approvals:decide", "tools:call"}),
        session_id=None,
        policy_version="demo-policy-v1",
    )


def build_server(artifacts: ArtifactStore, identity: IdentityContext) -> LocalMcpServer:
    server = LocalMcpServer(
        SERVER,
        "1.0.0",
        [
            ToolDescriptor(
                name="search_documents",
                description="Search the controlled demo corpus",
                input_schema={
                    "type": "object",
                    "properties": {"query": {"type": "string"}},
                    "required": ["query"],
                    "additionalProperties": False,
                },
                required_scope="tools:call",
            ),
            ToolDescriptor(
                name="write_report",
                description="Write the cited briefing as an artifact",
                input_schema={
                    "type": "object",
                    "properties": {"content": {"type": "string"}},
                    "required": ["content"],
                    "additionalProperties": False,
                },
                required_scope="tools:write",
            ),
        ],
    )

    async def search(arguments: dict[str, Any]) -> dict[str, Any]:
        return {"documents": list(DOCUMENTS), "total": len(DOCUMENTS), "query": arguments["query"]}

    async def write(arguments: dict[str, Any]) -> dict[str, Any]:
        data = arguments["content"].encode("utf-8")
        ref = await artifacts.put(identity, data, "text/markdown")
        return {"artifact_uri": ref.uri, "sha256": ref.sha256, "bytes": len(data)}

    server.register_handler("search_documents", search)
    server.register_handler("write_report", write)
    return server


def build_gateway(server: LocalMcpServer, executor) -> McpGateway:
    from aegisloop.mcp.registry import McpRegistry

    registry = McpRegistry()
    registry.register(server)
    return McpGateway(registry, ToolAccessController(DefaultPolicyEngine()), executor)


def scripted_step(step: int, total_steps: int = 3) -> dict[str, Any]:
    """The deterministic model: search, write, optionally continue, then answer.

    ``total_steps`` > 3 inserts plain ``continue`` turns between the two tool calls
    and the final answer, so a test can exercise a long multi-step task without
    inventing a second scenario.
    """
    if step == 1:
        return {
            "type": "tool_call",
            "tool": "search_documents",
            "arguments": {"query": GOAL},
            "milestones": ["sources_retrieved"],
            "usage": {"input_tokens": 420, "output_tokens": 80},
        }
    if step == 2:
        return {
            "type": "tool_call",
            "tool": "write_report",
            "arguments": {"content": REPORT},
            "milestones": ["report_written"],
            "usage": {"input_tokens": 460, "output_tokens": 120},
        }
    if step < total_steps:
        return {
            "type": "continue",
            "content": f"step {step} of {total_steps}",
            "usage": {"input_tokens": 380, "output_tokens": 20},
        }
    return {
        "type": "final_answer",
        "content": "Briefing written with two cited sources.",
        "milestones": ["claims_grounded"],
        "usage": {"input_tokens": 380, "output_tokens": 60},
    }


def digest(payload: dict[str, Any]) -> str:
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()
