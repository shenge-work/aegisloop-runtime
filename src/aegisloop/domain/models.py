from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from aegisloop.domain.enums import EventType, TaskStatus


def utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(slots=True)
class Task:
    tenant_id: str
    user_id: str
    goal: str
    harness_version: str
    model_config: dict[str, Any]
    budget: dict[str, int]
    id: str = field(default_factory=lambda: str(uuid4()))
    status: TaskStatus = TaskStatus.PENDING
    version: int = 0
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)


@dataclass(slots=True, frozen=True)
class TaskEvent:
    task_id: str
    event_seq: int
    event_type: EventType
    payload: dict[str, Any]
    schema_version: int = 1
    fencing_token: int = 0
    event_id: str = field(default_factory=lambda: str(uuid4()))
    created_at: datetime = field(default_factory=utc_now)
