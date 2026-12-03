"""Long-term memory: gated writes, pre-filtered recall, and tombstones that keep no text."""

import math
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from aegisloop.domain.errors import DomainError, Forbidden
from aegisloop.security.identity import IdentityContext

EMBEDDING_DIM = 8
MIN_CONFIDENCE = 0.5
MAX_CONTENT = 2000
DEFAULT_EMBEDDING_MODEL = "legacy-8"


class MemoryRejected(DomainError):
    pass


class MemoryUnavailable(DomainError):
    """The embedding or storage path is down; callers degrade instead of failing the task."""


class Visibility(StrEnum):
    PRIVATE = "private"
    TENANT = "tenant"
    PUBLIC = "public"


@dataclass(frozen=True, slots=True)
class MemoryRecord:
    id: str
    tenant_id: str
    user_id: str
    kind: str
    content: str
    visibility: str
    memory_scope: str
    source_task_id: str
    source_event_seq: int
    confidence: float
    created_at: datetime
    supersedes: str | None = None
    embedding: tuple[float, ...] = ()
    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    embedding_dim: int = EMBEDDING_DIM
    superseded_by: str | None = None
    deleted_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class MemoryQuery:
    embedding: tuple[float, ...]
    kind: str | None = None
    memory_scope: str | None = None
    embedding_model: str | None = None
    embedding_dim: int | None = None
    limit: int = 5


def default_now() -> datetime:
    return datetime.now(UTC)


class MemoryWriteGate:
    """Everything that has to be true before a memory is allowed to exist."""

    def check(self, record: MemoryRecord, identity: IdentityContext) -> None:
        if not identity.owns(record.tenant_id, record.user_id):
            raise Forbidden("a memory belongs to its author")
        if record.visibility not in {item.value for item in Visibility}:
            raise MemoryRejected(f"unknown visibility {record.visibility}")
        if record.visibility == Visibility.PUBLIC and record.kind == "secret":
            raise MemoryRejected("secrets cannot be public")
        if not record.content.strip() or len(record.content) > MAX_CONTENT:
            raise MemoryRejected("memory content is empty or too long")
        if record.confidence < MIN_CONFIDENCE:
            raise MemoryRejected("confidence below the write threshold")
        if not record.source_task_id or record.source_event_seq < 1:
            raise MemoryRejected("a memory must point at the event that produced it")
        if not record.embedding_model:
            raise MemoryRejected("embedding model is required")
        if record.embedding_dim < 1 or len(record.embedding) != record.embedding_dim:
            raise MemoryRejected(
                f"embedding must have {record.embedding_dim} dimensions, "
                f"got {len(record.embedding)}"
            )


def _distance(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    return math.sqrt(sum((a - b) ** 2 for a, b in zip(left, right, strict=True)))


def _visible(record: MemoryRecord, identity: IdentityContext, query: MemoryQuery) -> bool:
    if record.deleted_at is not None or record.superseded_by is not None:
        return False
    if not identity.owns(record.tenant_id, record.user_id):
        return False
    if query.kind is not None and record.kind != query.kind:
        return False
    if query.embedding_model is not None and record.embedding_model != query.embedding_model:
        return False
    if query.embedding_dim is not None and record.embedding_dim != query.embedding_dim:
        return False
    return not (query.memory_scope is not None and record.memory_scope != query.memory_scope)


class InMemoryMemoryStore:
    """Same semantics as PostgreSQL, small enough to reason about in tests."""

    def __init__(self) -> None:
        self._records: dict[str, MemoryRecord] = {}

    async def write(self, record: MemoryRecord, identity: IdentityContext) -> MemoryRecord:
        if record.supersedes:
            previous = self._records.get(record.supersedes)
            if previous is None or not identity.owns(previous.tenant_id, previous.user_id):
                raise Forbidden("cannot supersede a memory you do not own")
            self._records[record.supersedes] = _replace(previous, superseded_by=record.id)
        self._records[record.id] = record
        return record

    async def recall(self, query: MemoryQuery, identity: IdentityContext) -> list[MemoryRecord]:
        rows = [record for record in self._records.values() if _visible(record, identity, query)]
        ranked = sorted(rows, key=lambda record: _distance(query.embedding, record.embedding))
        return ranked[: query.limit]

    async def get(self, memory_id: str, identity: IdentityContext) -> MemoryRecord | None:
        record = self._records.get(memory_id)
        if record is None or record.deleted_at is not None:
            return None
        if not identity.owns(record.tenant_id, record.user_id):
            return None
        return record

    async def list_for(self, identity: IdentityContext, *, limit: int = 50) -> list[MemoryRecord]:
        rows = [
            record
            for record in self._records.values()
            if record.deleted_at is None
            and record.superseded_by is None
            and identity.owns(record.tenant_id, record.user_id)
        ]
        return sorted(rows, key=lambda record: record.created_at, reverse=True)[:limit]

    async def find_by_source(
        self,
        identity: IdentityContext,
        *,
        task_id: str,
        event_seq: int,
        kind: str,
    ) -> MemoryRecord | None:
        for record in self._records.values():
            if (
                record.deleted_at is None
                and record.superseded_by is None
                and record.tenant_id == identity.tenant_id
                and record.user_id == identity.user_id
                and record.source_task_id == task_id
                and record.source_event_seq == event_seq
                and record.kind == kind
            ):
                return record
        return None

    async def forget(
        self, memory_id: str, identity: IdentityContext, *, now: datetime | None = None
    ) -> None:
        record = self._records.get(memory_id)
        if record is None:
            return
        if not identity.owns(record.tenant_id, record.user_id):
            raise Forbidden("cannot forget another user's memory")
        self._records[memory_id] = _replace(
            record,
            content="",
            embedding=tuple(0.0 for _ in record.embedding),
            deleted_at=now or default_now(),
        )


def _replace(record: MemoryRecord, **changes: Any) -> MemoryRecord:
    values = {field: getattr(record, field) for field in record.__slots__}
    values.update(changes)
    return MemoryRecord(**values)
