"""Tool invocation records: the durable half of an at-least-once side effect."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from aegisloop.domain.errors import Conflict


class ToolInvocationStatus(StrEnum):
    STARTED = "STARTED"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"


@dataclass(slots=True, frozen=True)
class ToolInvocation:
    key: str
    request_hash: str
    status: ToolInvocationStatus
    attempt_count: int
    result: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))


def idempotency_conflict(key: str) -> Conflict:
    return Conflict(f"idempotency key {key} was already used with a different request")
