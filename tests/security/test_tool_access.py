"""Visibility and authorization are checked separately."""

import pytest

from aegisloop.domain.errors import Forbidden
from aegisloop.mcp.protocol import ToolDescriptor
from aegisloop.security.identity import IdentityContext
from aegisloop.security.policy import DefaultPolicyEngine
from aegisloop.security.tool_access import ToolAccessController

TOOLS = [
    ToolDescriptor(name="search", required_scope="docs:read"),
    ToolDescriptor(name="write", required_scope="docs:write"),
]


def _identity(*scopes: str) -> IdentityContext:
    return IdentityContext("user-a", "tenant-a", "user-a", frozenset(scopes), None, "v1")


def test_visibility_follows_scopes() -> None:
    controller = ToolAccessController(DefaultPolicyEngine())
    assert [tool.name for tool in controller.visible(_identity("docs:read"), TOOLS)] == ["search"]
    assert controller.visible(_identity("docs:write", "docs:read"), TOOLS) == TOOLS
    assert controller.visible(_identity(), TOOLS) == []


def test_direct_call_to_a_hidden_tool_is_still_refused() -> None:
    controller = ToolAccessController(DefaultPolicyEngine())
    with pytest.raises(Forbidden):
        controller.authorize(_identity("docs:read"), TOOLS[1])


def test_visible_tool_passes_authorization() -> None:
    controller = ToolAccessController(DefaultPolicyEngine())
    controller.authorize(_identity("docs:read"), TOOLS[0])


def test_scope_check_is_default_deny() -> None:
    controller = ToolAccessController(DefaultPolicyEngine())
    unknown = ToolDescriptor(name="shell", required_scope="")
    with pytest.raises(Forbidden):
        controller.authorize(_identity("docs:read"), unknown)
