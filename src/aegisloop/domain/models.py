from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from aegisloop.domain.enums import AttemptStatus, EventType, TaskStatus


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


@dataclass(slots=True)
class Attempt:
    """One execution attempt of a task; leases and fencing isolate worker failures."""

    task_id: str
    id: str = field(default_factory=lambda: str(uuid4()))
    status: AttemptStatus = AttemptStatus.QUEUED
    available_at: datetime = field(default_factory=utc_now)
    lease_owner: str | None = None
    lease_expires_at: datetime | None = None
    fencing_token: int = 0
    retry_count: int = 0
    priority: int = 0
    created_at: datetime = field(default_factory=utc_now)


@dataclass(slots=True, frozen=True)
class ArtifactRef:
    uri: str
    sha256: str
    size: int
    media_type: str


@dataclass(slots=True, frozen=True)
class CheckpointRecord:
    task_id: str
    last_event_seq: int
    state_json: dict[str, Any]
    state_hash: str
    harness_version: str
    created_at: datetime = field(default_factory=utc_now)


@dataclass(slots=True, frozen=True)
class OutboxMessage:
    topic: str
    payload: dict[str, Any]
    id: str = field(default_factory=lambda: str(uuid4()))
    attempts: int = 0
    published_at: datetime | None = None
    created_at: datetime = field(default_factory=utc_now)
