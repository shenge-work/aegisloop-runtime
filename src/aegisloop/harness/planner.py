"""Planner boundary: turning model output into exactly one command.

Models are not trusted to produce well-formed JSON. Parsing is deliberately forgiving
about envelopes (code fences, leading prose, a provider that labels everything
`final_answer`) and strict about meaning: an unknown `type`, a missing tool name, or
non-object arguments become an explicit invalid command instead of a guess.

A `final_answer` whose content is a JSON action is treated as the action: the
OpenAI-compatible adapter always returns that envelope, so the content is the real
signal. Plain prose stays a final answer.
"""

import json
from dataclasses import dataclass, field
from typing import Any

FINAL = "final"
TOOL = "tool"
INVALID = "invalid"
CONTINUE = "continue"

_FINAL_TYPES = {"final_answer", "final"}


@dataclass(frozen=True, slots=True)
class Command:
    kind: str
    content: str = ""
    tool: str = ""
    arguments: dict[str, Any] = field(default_factory=dict)
    error: str = ""


class Planner:
    def parse(self, result: dict[str, Any]) -> Command:
        declared = str(result.get("type") or "")
        if declared == "tool_call":
            return self._tool(result)
        if declared == CONTINUE:
            return Command(kind=CONTINUE, content=str(result.get("content") or ""))

        content = str(result.get("content") or "")
        if declared not in _FINAL_TYPES:
            # No declared type at all: the content is the only signal.
            return self._from_content(content)

        payload = self._loads(_strip_fence(content))
        if isinstance(payload, dict) and _is_action(payload):
            return self._from_payload(payload)
        return Command(kind=FINAL, content=content.strip())

    def _from_content(self, raw: str) -> Command:
        text = raw.strip()
        if not text:
            return Command(kind=INVALID, error="model returned no content")
        payload = self._loads(_strip_fence(text))
        if payload is None:
            return Command(kind=FINAL, content=text)
        if not isinstance(payload, dict):
            return Command(kind=INVALID, error="action must be a JSON object")
        return self._from_payload(payload)

    def _from_payload(self, payload: dict[str, Any]) -> Command:
        declared = str(payload.get("type") or "")
        if declared == "tool_call" or ("tool" in payload and "type" not in payload):
            return self._tool(payload)
        if declared in _FINAL_TYPES or "content" in payload:
            return Command(kind=FINAL, content=str(payload.get("content") or ""))
        return Command(kind=INVALID, error=f"unknown action type {declared!r}")

    def _tool(self, payload: dict[str, Any]) -> Command:
        name = payload.get("tool") or payload.get("tool_name") or payload.get("name")
        arguments = payload.get("arguments")
        if arguments is None:
            arguments = {}
        if not isinstance(name, str) or not name.strip():
            return Command(kind=INVALID, error="tool_call has no tool name")
        if not isinstance(arguments, dict):
            return Command(kind=INVALID, error="tool_call arguments must be an object")
        return Command(kind=TOOL, tool=name.strip(), arguments=arguments)

    @staticmethod
    def _loads(text: str) -> Any:
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end <= start:
            return None
        try:
            return json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            return None


def _strip_fence(text: str) -> str:
    stripped = text.strip()
    if not stripped.startswith("```"):
        return stripped
    stripped = stripped.strip("`").strip()
    if stripped.startswith("json"):
        stripped = stripped[4:]
    return stripped.strip()


def _is_action(payload: dict[str, Any]) -> bool:
    return payload.get("type") == "tool_call" or ("tool" in payload and "arguments" in payload)


__all__ = ["CONTINUE", "FINAL", "INVALID", "TOOL", "Command", "Planner"]
