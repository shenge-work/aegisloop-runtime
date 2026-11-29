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
