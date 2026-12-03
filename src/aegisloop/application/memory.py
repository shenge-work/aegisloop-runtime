"""Long-term memory as a runtime capability, not just a repository.

Writes come from the control plane: the runner derives an episodic memory from a
committed task outcome. The model never decides what becomes a memory, which is
the same rule that keeps authorization out of the model. Recall is pre-filtered by
tenant and user before any similarity ordering.
"""

import inspect
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import uuid4

from aegisloop.application.ports import MemoryStore
from aegisloop.domain.errors import ResourceNotFound
from aegisloop.memory.store import (
    MAX_CONTENT,
    MemoryQuery,
    MemoryRecord,
    MemoryRejected,
    MemoryUnavailable,
    MemoryWriteGate,
    default_now,
)
from aegisloop.security.identity import IdentityContext


class MemoryService:
    def __init__(
        self,
        store: MemoryStore,
        embedder: object,
        *,
        gate: MemoryWriteGate | None = None,
        clock: Callable[[], datetime] = default_now,
    ) -> None:
        self._store = store
        self._embedder = embedder
        self._gate = gate or MemoryWriteGate()
        self._clock = clock

    @property
    def embedding_model(self) -> str:
        return str(getattr(self._embedder, "model", "unknown"))

    @property
    def embedding_dim(self) -> int:
        return int(getattr(self._embedder, "dim", 0))

    async def _embed(self, text: str) -> tuple[float, ...]:
        value = self._embedder.embed(text)  # type: ignore[attr-defined]
        if inspect.isawaitable(value):
            value = await value
        vector = tuple(float(item) for item in value)  # type: ignore[union-attr]
        if not vector:
            raise MemoryUnavailable("embedding provider returned an empty vector")
        return vector

    async def recall(
        self,
        identity: IdentityContext,
        text: str,
        *,
        kind: str | None = None,
        memory_scope: str | None = None,
        limit: int = 3,
    ) -> tuple[list[MemoryRecord], tuple[float, ...]]:
        if limit < 1:
            return [], ()
        vector = await self._embed(text)
        query = MemoryQuery(
            embedding=vector,
            kind=kind,
            memory_scope=memory_scope,
            embedding_model=self.embedding_model,
            embedding_dim=self.embedding_dim,
            limit=limit,
        )
        return await self._store.recall(query, identity), vector

    async def remember_episodic(
        self,
        identity: IdentityContext,
        *,
        task_id: str,
        event_seq: int,
        content: str,
        confidence: float = 0.6,
        supersedes: str | None = None,
    ) -> MemoryRecord:
        existing = await self._store.find_by_source(
            identity, task_id=task_id, event_seq=event_seq, kind="episodic"
        )
        if existing is not None:
            return existing

        body = content.strip()
        if not body:
            raise MemoryRejected("episodic memory content is empty")
        body = body[:MAX_CONTENT]
        vector = await self._embed(body)
        record = MemoryRecord(
            id=str(uuid4()),
            tenant_id=identity.tenant_id,
            user_id=identity.user_id,
            kind="episodic",
            content=body,
            visibility="private",
            memory_scope="task",
            source_task_id=task_id,
            source_event_seq=event_seq,
            confidence=confidence,
            created_at=self._clock().astimezone(UTC),
            supersedes=supersedes,
            embedding=vector,
            embedding_model=self.embedding_model,
            embedding_dim=self.embedding_dim,
        )
        self._gate.check(record, identity)
        return await self._store.write(record, identity)

    async def forget(self, identity: IdentityContext, memory_id: str) -> None:
        record = await self._store.get(memory_id, identity)
        if record is None:
            raise ResourceNotFound(f"memory {memory_id} does not exist")
        await self._store.forget(memory_id, identity, now=self._clock())

    async def list_for(self, identity: IdentityContext, *, limit: int = 50) -> list[MemoryRecord]:
        return await self._store.list_for(identity, limit=limit)


__all__ = ["MemoryService"]
