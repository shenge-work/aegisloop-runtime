"""Outbox store: the event and its side effect commit in the same transaction."""

import asyncio
from datetime import datetime
from typing import Any
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aegisloop.domain.models import OutboxMessage
from aegisloop.infrastructure.persistence.tables import outbox


def _message(row: Any) -> OutboxMessage:
    return OutboxMessage(
        topic=row["topic"],
        payload=dict(row["payload"]),
        id=row["id"],
        attempts=row["attempts"],
        published_at=row["published_at"],
        created_at=row["created_at"],
    )


class InMemoryOutboxStore:
    def __init__(self) -> None:
        self._rows: list[OutboxMessage] = []
        self._lock = asyncio.Lock()

    async def enqueue(self, topic: str, payload: dict[str, Any], *, now: datetime) -> str:
        async with self._lock:
            message = OutboxMessage(topic=topic, payload=payload, id=str(uuid4()), created_at=now)
            self._rows.append(message)
            return message.id

    async def pending(self, *, limit: int) -> list[OutboxMessage]:
        async with self._lock:
            return [row for row in self._rows if row.published_at is None][:limit]

    async def record_attempt(self, message_id: str, *, now: datetime) -> int:
        async with self._lock:
            for index, row in enumerate(self._rows):
                if row.id == message_id:
                    updated = OutboxMessage(
                        topic=row.topic,
                        payload=row.payload,
                        id=row.id,
                        attempts=row.attempts + 1,
                        published_at=row.published_at,
                        created_at=row.created_at,
                    )
                    self._rows[index] = updated
                    return updated.attempts
        raise KeyError(message_id)

    async def confirm(self, message_id: str, *, now: datetime) -> None:
        async with self._lock:
            for index, row in enumerate(self._rows):
                if row.id == message_id:
                    self._rows[index] = OutboxMessage(
                        topic=row.topic,
                        payload=row.payload,
                        id=row.id,
                        attempts=row.attempts,
                        published_at=now,
                        created_at=row.created_at,
                    )
                    return
        raise KeyError(message_id)


class PostgresOutboxStore:
    """`session` binds this store to a caller's transaction; leave it out for standalone use."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        session: AsyncSession | None = None,
    ) -> None:
        self._sessions = session_factory
        self._session = session

    async def enqueue(self, topic: str, payload: dict[str, Any], *, now: datetime) -> str:
        message_id = str(uuid4())
        values = dict(
            id=message_id,
            topic=topic,
            payload=payload,
            attempts=0,
            created_at=now,
        )
        if self._session is not None:
            await self._session.execute(sa.insert(outbox).values(**values))
            return message_id
        async with self._sessions() as session, session.begin():
            await session.execute(sa.insert(outbox).values(**values))
        return message_id

    async def pending(self, *, limit: int) -> list[OutboxMessage]:
        async with self._sessions() as session:
            rows = (
                await session.execute(
                    sa.select(outbox)
                    .where(outbox.c.published_at.is_(None))
                    .order_by(outbox.c.created_at)
                    .limit(limit)
                )
            ).mappings()
            return [_message(row) for row in rows]

    async def record_attempt(self, message_id: str, *, now: datetime) -> int:
        async with self._sessions() as session, session.begin():
            result = await session.execute(
                sa.update(outbox)
                .where(outbox.c.id == message_id)
                .values(attempts=outbox.c.attempts + 1)
                .returning(outbox.c.attempts)
            )
            return result.scalar_one()

    async def confirm(self, message_id: str, *, now: datetime) -> None:
        async with self._sessions() as session, session.begin():
            await session.execute(
                sa.update(outbox).where(outbox.c.id == message_id).values(published_at=now)
            )
