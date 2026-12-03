"""Delivery receipt store: one durable row per outbox message."""

import asyncio
from datetime import datetime
from typing import Any
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aegisloop.domain.delivery import DeliveryReceipt, DeliveryStatus
from aegisloop.domain.models import OutboxMessage
from aegisloop.infrastructure.persistence.tables import message_delivery


def _receipt(row: Any) -> DeliveryReceipt:
    return DeliveryReceipt(
        id=row["id"],
        outbox_id=row["outbox_id"],
        topic=row["topic"],
        task_id=row["task_id"],
        tenant_id=row["tenant_id"],
        user_id=row["user_id"],
        in_reply_to=row["in_reply_to"],
        status=DeliveryStatus(row["status"]),
        attempts=row["attempts"],
        last_error=row["last_error"],
        attempted_at=row["attempted_at"],
        delivered_at=row["delivered_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class InMemoryDeliveryStore:
    def __init__(self) -> None:
        self._rows: dict[str, DeliveryReceipt] = {}
        self._lock = asyncio.Lock()

    async def attempt(
        self,
        message: OutboxMessage,
        *,
        task_id: str | None,
        tenant_id: str,
        user_id: str,
        now: datetime,
    ) -> DeliveryReceipt:
        async with self._lock:
            row = self._rows.get(message.id)
            if row is None:
                row = DeliveryReceipt(
                    outbox_id=message.id,
                    topic=message.topic,
                    task_id=task_id,
                    tenant_id=tenant_id,
                    user_id=user_id,
                    in_reply_to=message.payload.get("in_reply_to"),
                    created_at=now,
                )
            row = DeliveryReceipt(
                id=row.id,
                outbox_id=row.outbox_id,
                topic=row.topic,
                task_id=task_id if task_id is not None else row.task_id,
                tenant_id=tenant_id or row.tenant_id,
                user_id=user_id or row.user_id,
                in_reply_to=row.in_reply_to,
                status=DeliveryStatus.ATTEMPTED,
                attempts=row.attempts + 1,
                last_error=row.last_error,
                attempted_at=now,
                delivered_at=row.delivered_at,
                created_at=row.created_at,
                updated_at=now,
            )
            self._rows[message.id] = row
            return row

    async def mark_delivered(self, outbox_id: str, *, now: datetime) -> DeliveryReceipt:
        async with self._lock:
            row = self._rows[outbox_id]
            row = DeliveryReceipt(
                id=row.id,
                outbox_id=row.outbox_id,
                topic=row.topic,
                task_id=row.task_id,
                tenant_id=row.tenant_id,
                user_id=row.user_id,
                in_reply_to=row.in_reply_to,
                status=DeliveryStatus.DELIVERED,
                attempts=row.attempts,
                last_error="",
                attempted_at=row.attempted_at,
                delivered_at=now,
                created_at=row.created_at,
                updated_at=now,
            )
            self._rows[outbox_id] = row
            return row

    async def mark_failed(self, outbox_id: str, *, error: str, now: datetime) -> DeliveryReceipt:
        async with self._lock:
            row = self._rows[outbox_id]
            row = DeliveryReceipt(
                id=row.id,
                outbox_id=row.outbox_id,
                topic=row.topic,
                task_id=row.task_id,
                tenant_id=row.tenant_id,
                user_id=row.user_id,
                in_reply_to=row.in_reply_to,
                status=DeliveryStatus.FAILED,
                attempts=row.attempts,
                last_error=error,
                attempted_at=row.attempted_at,
                delivered_at=row.delivered_at,
                created_at=row.created_at,
                updated_at=now,
            )
            self._rows[outbox_id] = row
            return row

    async def get(self, outbox_id: str) -> DeliveryReceipt | None:
        return self._rows.get(outbox_id)

    async def list_for_task(self, task_id: str, *, limit: int = 50) -> list[DeliveryReceipt]:
        rows = [row for row in self._rows.values() if row.task_id == task_id]
        return rows[:limit]


class PostgresDeliveryStore:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        session: AsyncSession | None = None,
    ) -> None:
        self._sessions = session_factory
        self._session = session

    async def attempt(
        self,
        message: OutboxMessage,
        *,
        task_id: str | None,
        tenant_id: str,
        user_id: str,
        now: datetime,
    ) -> DeliveryReceipt:
        values = dict(
            id=str(uuid4()),
            outbox_id=message.id,
            topic=message.topic,
            task_id=task_id,
            tenant_id=tenant_id or "system",
            user_id=user_id or "system",
            in_reply_to=message.payload.get("in_reply_to"),
            status=DeliveryStatus.ATTEMPTED.value,
            attempts=1,
            last_error="",
            attempted_at=now,
            delivered_at=None,
            created_at=now,
            updated_at=now,
        )
        statement = pg_insert(message_delivery).values(**values)
        statement = statement.on_conflict_do_update(
            index_elements=[message_delivery.c.outbox_id],
            set_={
                "task_id": sa.func.coalesce(statement.excluded.task_id, message_delivery.c.task_id),
                "status": DeliveryStatus.ATTEMPTED.value,
                "attempts": message_delivery.c.attempts + 1,
                "attempted_at": now,
                "updated_at": now,
            },
        ).returning(message_delivery)
        if self._session is not None:
            row = (await self._session.execute(statement)).mappings().one()
            return _receipt(row)
        async with self._sessions() as session, session.begin():
            row = (await session.execute(statement)).mappings().one()
            return _receipt(row)

    async def mark_delivered(self, outbox_id: str, *, now: datetime) -> DeliveryReceipt:
        values = dict(
            status=DeliveryStatus.DELIVERED.value,
            last_error="",
            delivered_at=now,
            updated_at=now,
        )
        if self._session is not None:
            row = (
                (
                    await self._session.execute(
                        sa.update(message_delivery)
                        .where(message_delivery.c.outbox_id == outbox_id)
                        .values(**values)
                        .returning(message_delivery)
                    )
                )
                .mappings()
                .one()
            )
            return _receipt(row)
        async with self._sessions() as session, session.begin():
            row = (
                (
                    await session.execute(
                        sa.update(message_delivery)
                        .where(message_delivery.c.outbox_id == outbox_id)
                        .values(**values)
                        .returning(message_delivery)
                    )
                )
                .mappings()
                .one()
            )
            return _receipt(row)

    async def mark_failed(self, outbox_id: str, *, error: str, now: datetime) -> DeliveryReceipt:
        values = dict(
            status=DeliveryStatus.FAILED.value,
            last_error=error[:2000],
            updated_at=now,
        )
        if self._session is not None:
            row = (
                (
                    await self._session.execute(
                        sa.update(message_delivery)
                        .where(message_delivery.c.outbox_id == outbox_id)
                        .values(**values)
                        .returning(message_delivery)
                    )
                )
                .mappings()
                .one()
            )
            return _receipt(row)
        async with self._sessions() as session, session.begin():
            row = (
                (
                    await session.execute(
                        sa.update(message_delivery)
                        .where(message_delivery.c.outbox_id == outbox_id)
                        .values(**values)
                        .returning(message_delivery)
                    )
                )
                .mappings()
                .one()
            )
            return _receipt(row)

    async def get(self, outbox_id: str) -> DeliveryReceipt | None:
        if self._session is not None:
            row = (
                (
                    await self._session.execute(
                        sa.select(message_delivery).where(message_delivery.c.outbox_id == outbox_id)
                    )
                )
                .mappings()
                .first()
            )
            return _receipt(row) if row is not None else None
        async with self._sessions() as session:
            row = (
                (
                    await session.execute(
                        sa.select(message_delivery).where(message_delivery.c.outbox_id == outbox_id)
                    )
                )
                .mappings()
                .first()
            )
            return _receipt(row) if row is not None else None

    async def list_for_task(self, task_id: str, *, limit: int = 50) -> list[DeliveryReceipt]:
        async with self._sessions() as session:
            rows = (
                await session.execute(
                    sa.select(message_delivery)
                    .where(message_delivery.c.task_id == task_id)
                    .order_by(message_delivery.c.created_at)
                    .limit(limit)
                )
            ).mappings()
            return [_receipt(row) for row in rows]


__all__ = ["InMemoryDeliveryStore", "PostgresDeliveryStore"]
