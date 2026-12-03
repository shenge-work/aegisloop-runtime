"""Typed file tools: root confinement, size cap, patch semantics, and scope."""

import os
from pathlib import Path

import pytest

from aegisloop.application.tool_executor import ToolExecutor
from aegisloop.domain.errors import Forbidden
from aegisloop.harness.dispatcher import ToolDispatcher
from aegisloop.infrastructure.persistence.tool_calls import InMemoryToolInvocationStore
from aegisloop.infrastructure.tools import build_default_registry
from aegisloop.mcp.gateway import McpGateway
from aegisloop.security.identity import IdentityContext
from aegisloop.security.policy import DecisionKind, DefaultPolicyEngine
from aegisloop.security.tool_access import ToolAccessController
from aegisloop.tools.gateway import build_idempotency_key


def _identity(*scopes: str) -> IdentityContext:
    return IdentityContext("user-a", "tenant-a", "user-a", frozenset(scopes), None, "v1")


def _gateway(root: Path) -> McpGateway:
    registry = build_default_registry(root)
    return McpGateway(
        registry,
        ToolAccessController(DefaultPolicyEngine()),
        ToolExecutor(InMemoryToolInvocationStore()),
    )


async def _call(gateway: McpGateway, tool: str, arguments: dict, step: int = 1) -> dict:
    result = await gateway.invoke(
        _identity("tools:call"),
        "runtime",
        tool,
        arguments,
        build_idempotency_key("tenant-a", "task-1", step, tool),
    )
    return result["content"][0]["json"]


async def test_write_then_read_respects_root_and_returns_hash(tmp_path: Path) -> None:
    gateway = _gateway(tmp_path)

    written = await _call(gateway, "write_file", {"path": "notes/a.txt", "content": "hello"})
    assert written["path"] == "notes/a.txt"
    assert written["created"] is True

    read = await _call(gateway, "read_file", {"path": "notes/a.txt"}, step=2)
    assert read["content"] == "hello"
    assert read["bytes"] == 5
    assert len(read["sha256"]) == 64


async def test_parent_traversal_is_out_of_root(tmp_path: Path) -> None:
    gateway = _gateway(tmp_path)

    result = await _call(gateway, "read_file", {"path": "../../etc/passwd"})
    assert result == {"error": "path_out_of_root"}


async def test_symlink_escape_is_out_of_root(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("secret", encoding="utf-8")
    os.symlink(outside, root / "link")
    gateway = _gateway(root)

    result = await _call(gateway, "read_file", {"path": "link/secret.txt"})
    assert result == {"error": "path_out_of_root"}


async def test_file_over_the_cap_is_rejected_not_truncated(tmp_path: Path) -> None:
    gateway = _gateway(tmp_path)
    big = "x" * (1024 * 1024 + 1)

    written = await _call(gateway, "write_file", {"path": "big.txt", "content": big})
    assert written["error"] == "file_too_large"

    (tmp_path / "big.txt").write_text(big, encoding="utf-8")
    read = await _call(gateway, "read_file", {"path": "big.txt"}, step=2)
    assert read["error"] == "file_too_large"
    assert read["max_bytes"] == 1024 * 1024


async def test_patch_requires_unambiguous_match_unless_replace_all(tmp_path: Path) -> None:
    gateway = _gateway(tmp_path)
    await _call(gateway, "write_file", {"path": "dup.txt", "content": "a a"})

    ambiguous = await _call(
        gateway, "patch", {"path": "dup.txt", "old_text": "a", "new_text": "b"}, step=2
    )
    assert ambiguous == {"error": "patch_ambiguous", "occurrences": 2}

    replaced = await _call(
        gateway,
        "patch",
        {"path": "dup.txt", "old_text": "a", "new_text": "b", "replace_all": True},
        step=3,
    )
    assert replaced["replacements"] == 2
    assert (tmp_path / "dup.txt").read_text(encoding="utf-8") == "b b"


async def test_search_returns_path_line_content(tmp_path: Path) -> None:
    (tmp_path / "nested").mkdir()
    (tmp_path / "nested" / "notes.txt").write_text("alpha\nbeta\n", encoding="utf-8")
    gateway = _gateway(tmp_path)

    result = await _call(gateway, "search_files", {"query": "beta"})
    assert result == {"matches": ["nested/notes.txt:2:beta"], "count": 1, "truncated": False}


async def test_write_tools_are_high_risk_and_reads_need_scope(tmp_path: Path) -> None:
    registry = build_default_registry(tmp_path)
    server = registry.resolve("runtime")
    assert server.descriptor("write_file").risk == "high"
    assert server.descriptor("patch").risk == "high"
    assert server.descriptor("read_file").risk == "low"

    dispatcher = ToolDispatcher(
        _gateway(tmp_path),
        registry=registry,
        access=ToolAccessController(DefaultPolicyEngine()),
    )
    assert (
        dispatcher.assess_for(_identity("tools:call"), "write_file")[1].kind == DecisionKind.APPROVE
    )
    assert dispatcher.assess_for(_identity("tools:call"), "read_file")[1].kind == DecisionKind.ALLOW

    gateway = _gateway(tmp_path)
    key = build_idempotency_key("tenant-a", "task-1", 1, "write_file")
    with pytest.raises(Forbidden):
        await gateway.invoke(
            _identity(), "runtime", "write_file", {"path": "x.txt", "content": "x"}, key
        )
