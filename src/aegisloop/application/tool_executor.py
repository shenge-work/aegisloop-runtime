"""Tool execution with a durable idempotency key.

Only one caller ever owns a key at a time. A finished call returns its cached
result; a call whose owner died is resumed once its STARTED row goes stale. The
external tool still has to be idempotent on the key — this layer guarantees it is
called with the same key every time and that at most one caller runs at once.

When a tool declares itself not retry-safe, a resumed call is never executed
blindly: the record moves to UNKNOWN and a reconciler has to resolve it.
"""

from collections.abc import Callable, Coroutine
from datetime import datetime
from typing import Any, Protocol

from aegisloop.application.ports import ToolInvocationStore
from aegisloop.domain.errors import Conflict, ReconcileRequired
from aegisloop.domain.models import utc_now
from aegisloop.domain.tool import ToolInvocationStatus
from aegisloop.tools.gateway import request_hash


class ToolCallInFlight(Conflict):
    """Another live worker owns this key; retry later instead of running the tool."""


class Tool(Protocol):
    retry_safe: bool

    async def invoke(self, request: dict[str, Any], idempotency_key: str) -> dict[str, Any]: ...


class ToolExecutor:
    def __init__(
        self,
        store: ToolInvocationStore,
        *,
        stale_after_seconds: int = 300,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._store = store
        self._stale_after_seconds = stale_after_seconds
        self._clock = clock

    async def execute(
        self,
        key: str,
        request: dict[str, Any],
        tool: Tool | Callable[[dict[str, Any], str], Coroutine[Any, Any, dict[str, Any]]],
    ) -> dict[str, Any]:
        now = self._clock()
        record, owner = await self._store.begin(
            key,
            request_hash(request),
            now=now,
            stale_after_seconds=self._stale_after_seconds,
        )
        if not owner:
            if record.status is ToolInvocationStatus.SUCCEEDED:
                return dict(record.result or {})
            if record.status is ToolInvocationStatus.UNKNOWN:
                raise ReconcileRequired(key)
            raise ToolCallInFlight(key)

        retry_safe = getattr(tool, "retry_safe", True)
        if not retry_safe and record.attempt_count > 1:
            await self._store.mark_unknown(
                key,
                {
                    "type": "ReconcileRequired",
                    "message": "previous attempt may have taken effect but never returned",
                    "attempt_count": record.attempt_count,
                },
                now=self._clock(),
            )
            raise ReconcileRequired(key)

        invoke = tool.invoke if hasattr(tool, "invoke") else tool
        try:
            result = await invoke(request, key)
        except Exception as exc:  # noqa: BLE001 - recorded, then re-raised
            await self._store.fail(
                key,
                {"type": type(exc).__name__, "message": str(exc)},
                now=self._clock(),
            )
            raise
        await self._store.succeed(key, result, now=self._clock())
        return dict(result)

    async def resolve(self, key: str, confirmed_result: dict[str, Any]) -> dict[str, Any]:
        """Record the outcome a reconciler established for an UNKNOWN call."""
        await self._store.succeed(key, confirmed_result, now=self._clock())
        return dict(confirmed_result)
