from copy import deepcopy
from typing import Any


class FakeModelProvider:
    """Deterministic model used by recovery and policy tests, not quality benchmarks."""

    def __init__(self, responses: list[dict[str, Any]] | None = None) -> None:
        self._responses = deepcopy(responses or [])
        self.requests: list[dict[str, Any]] = []

    async def invoke(self, request: dict[str, Any]) -> dict[str, Any]:
        self.requests.append(deepcopy(request))
        if self._responses:
            return deepcopy(self._responses.pop(0))
        return {"type": "final_answer", "content": "FakeModel deterministic response"}


class FakeToolCallingProvider:
    """A stateless load-test model: one echo tool call, then a final answer.

    It decides from the transcript, not from local counters, so a worker restart
    or a replay produces the same decision and the tool key stays stable.
    """

    async def invoke(self, request: dict[str, Any]) -> dict[str, Any]:
        messages = request.get("messages") or []
        already_called = any(
            message.get("role") == "user"
            and str(message.get("content", "")).startswith("[result from ")
            for message in messages
        )
        if already_called:
            return {"type": "final_answer", "content": "load-test done"}
        return {
            "type": "tool_call",
            "tool": "runtime.echo",
            "arguments": {"text": f"load:{request.get('task_id', '')}"},
        }


__all__ = ["FakeModelProvider", "FakeToolCallingProvider"]
