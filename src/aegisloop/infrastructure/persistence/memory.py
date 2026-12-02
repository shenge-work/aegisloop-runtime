"""PostgreSQL memory: filters run in SQL before the vector ordering does."""

from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aegisloop.domain.errors import Forbidden
from aegisloop.memory.store import MemoryQuery, MemoryRecord, _replace
from aegisloop.security.identity import IdentityContext


def to_vector(values: tuple[float, ...]) -> str:
    return "[" + ",".join(f"{value:.6f}" for value in values) + "]"


def from_vector(text: str) -> tuple[float, ...]:
    return tuple(float(part) for part in text.strip("[]").split(","))


_COLUMNS = """
    id, tenant_id, user_id, kind, content, visibility, memory_scope,
    source_task_id, source_event_seq, confidence, created_at,
    supersedes, superseded_by, deleted_at, embedding::text AS embedding_text
"""


def _to_record(row: Any) -> MemoryRecord:
    return MemoryRecord(
        id=row["id"],
        tenant_id=row["tenant_id"],
        user_id=row["user_id"],
        kind=row["kind"],
        content=row["content"],
        visibility=row["visibility"],
        memory_scope=row["memory_scope"],
        source_task_id=row["source_task_id"],
        source_event_seq=row["source_event_seq"],
        confidence=row["confidence"],
        created_at=row["created_at"],
        supersedes=row["supersedes"],
        embedding=from_vector(row["embedding_text"]),
        superseded_by=row["superseded_by"],
        deleted_at=row["deleted_at"],
    )


class PostgresMemoryStore:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    async def write(self, record: MemoryRecord, identity: IdentityContext) -> MemoryRecord:
        async with self._sessions() as session, session.begin():
            if record.supersedes:
                result = await session.execute(
                    sa.text(
                        "UPDATE memory_records SET superseded_by = :new_id "
                        "WHERE id = :old_id AND tenant_id = :tenant AND user_id = :user"
                    ),
                    {
                        "new_id": record.id,
                        "old_id": record.supersedes,
                        "tenant": identity.tenant_id,
                        "user": identity.user_id,
                    },
                )
                if result.rowcount == 0:
                    raise Forbidden("cannot supersede a memory you do not own")

            await session.execute(
                sa.text(
                    """
                    INSERT INTO memory_records
                        (id, tenant_id, user_id, kind, content, visibility, memory_scope,
                         source_task_id, source_event_seq, confidence, supersedes, created_at,
                         embedding)
                    VALUES
                        (:id, :tenant, :user, :kind, :content, :visibility, :scope,
                         :task, :seq, :confidence, :supersedes, :created_at,
                         CAST(:embedding AS vector))
                    """
                ),
                {
                    "id": record.id,
                    "tenant": record.tenant_id,
                    "user": record.user_id,
                    "kind": record.kind,
                    "content": record.content,
                    "visibility": record.visibility,
                    "scope": record.memory_scope,
                    "task": record.source_task_id,
                    "seq": record.source_event_seq,
                    "confidence": record.confidence,
                    "supersedes": record.supersedes,
                    "created_at": record.created_at,
                    "embedding": to_vector(record.embedding),
                },
            )
        return record

    async def recall(self, query: MemoryQuery, identity: IdentityContext) -> list[MemoryRecord]:
        sql = sa.text(
            f"SELECT {_COLUMNS} FROM memory_records "
            "WHERE tenant_id = :tenant AND user_id = :user "
            "AND deleted_at IS NULL AND superseded_by IS NULL "
            "AND (:kind = '' OR kind = :kind) "
            "AND (:scope = '' OR memory_scope = :scope) "
            "ORDER BY embedding <-> CAST(:query AS vector) "
            "LIMIT :limit"
        )
        async with self._sessions() as session:
            rows = (
                await session.execute(
                    sql,
                    {
                        "tenant": identity.tenant_id,
                        "user": identity.user_id,
                        "kind": query.kind or "",
                        "scope": query.memory_scope or "",
                        "query": to_vector(query.embedding),
                        "limit": query.limit,
                    },
                )
            ).mappings()
            return [_to_record(row) for row in rows]

    async def get(self, memory_id: str, identity: IdentityContext) -> MemoryRecord | None:
        async with self._sessions() as session:
            row = (
                (
                    await session.execute(
                        sa.text(
                            f"SELECT {_COLUMNS} FROM memory_records "
                            "WHERE id = :id AND tenant_id = :tenant AND user_id = :user "
                            "AND deleted_at IS NULL"
                        ),
                        {"id": memory_id, "tenant": identity.tenant_id, "user": identity.user_id},
                    )
                )
                .mappings()
                .first()
            )
            return None if row is None else _to_record(row)

    async def forget(self, memory_id: str, identity: IdentityContext, *, now: datetime) -> None:
        async with self._sessions() as session, session.begin():
            record = (
                (
                    await session.execute(
                        sa.text(f"SELECT {_COLUMNS} FROM memory_records WHERE id = :id"),
                        {"id": memory_id},
                    )
                )
                .mappings()
                .first()
            )
            if record is None:
                return
            if not identity.owns(record["tenant_id"], record["user_id"]):
                raise Forbidden("cannot forget another user's memory")
            dims = len(from_vector(record["embedding_text"]))
            tombstone = _replace(
                _to_record(record), content="", embedding=tuple(0.0 for _ in range(dims))
            )
            await session.execute(
                sa.text(
                    """
                    UPDATE memory_records
                    SET content = :content,
                        embedding = CAST(:embedding AS vector),
                        deleted_at = :now
                    WHERE id = :id
                    """
                ),
                {
                    "content": tombstone.content,
                    "embedding": to_vector(tombstone.embedding),
                    "now": now,
                    "id": memory_id,
                },
            )
