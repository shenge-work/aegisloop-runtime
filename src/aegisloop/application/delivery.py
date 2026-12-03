"""Delivery receipts as first-class runtime events.

Every outbox attempt is recorded before the sink is called. A success closes the
receipt; a failure keeps the message pending and records the error. Task events
make the delivery chain replay-visible, and audit entries put it under the same
hash chain as authorization decisions.
"""

from collections.abc import Callable
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aegisloop.application.ports import AuditStore
from aegisloop.domain.audit import AuditEntry
from aegisloop.domain.delivery import DeliveryReceipt
from aegisloop.domain.enums import EventType
from aegisloop.domain.models import OutboxMessage, utc_now
from aegisloop.infrastructure.persistence.delivery import (
    InMemoryDeliveryStore,
    PostgresDeliveryStore,
)
from aegisloop.infrastructure.persistence.postgres import PostgresEventStore
from aegisloop.infrastructure.persistence.tables import tasks


class DeliveryRecorder:
    def __init__(
        self,
        store: PostgresDeliveryStore | InMemoryDeliveryStore,
        *,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        audit: AuditStore | None = None,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._store = store
        self._sessions = session_factory
        self._audit = audit
        self._clock = clock

    async def attempted(self, message: OutboxMessage, *, attempts: int) -> DeliveryReceipt:
        now = self._clock()
        task_id, tenant_id, user_id = await self._task_identity(message)
        receipt = await self._store.attempt(
            message,
            task_id=task_id,
            tenant_id=tenant_id,
            user_id=user_id,
            now=now,
        )
        if task_id is not None:
            await self._append_event(
                task_id,
                EventType.DELIVERY_ATTEMPTED,
                {
                    "outbox_id": message.id,
                    "topic": message.topic,
                    "attempt": attempts,
                    "status": receipt.status.value,
                },
            )
        await self._audit_append(
            task_id=task_id,
            tenant_id=receipt.tenant_id,
            user_id=receipt.user_id,
            action="delivery.attempted",
            resource_id=message.id,
            decision="allow",
            reason=f"topic={message.topic} attempt={attempts}",
        )
        return receipt

    async def delivered(self, message: OutboxMessage) -> DeliveryReceipt:
        now = self._clock()
        receipt = await self._store.mark_delivered(message.id, now=now)
        await self._audit_append(
            task_id=receipt.task_id,
            tenant_id=receipt.tenant_id,
            user_id=receipt.user_id,
            action="delivery.delivered",
            resource_id=message.id,
            decision="allow",
            reason=f"topic={message.topic}",
        )
        return receipt

    async def failed(self, message: OutboxMessage, *, error: str) -> DeliveryReceipt:
        now = self._clock()
        receipt = await self._store.mark_failed(message.id, error=error, now=now)
        if receipt.task_id is not None:
            await self._append_event(
                receipt.task_id,
                EventType.DELIVERY_FAILED,
                {
                    "outbox_id": message.id,
                    "topic": message.topic,
                    "attempt": receipt.attempts,
                    "error": error[:2000],
                },
            )
        await self._audit_append(
            task_id=receipt.task_id,
            tenant_id=receipt.tenant_id,
            user_id=receipt.user_id,
            action="delivery.failed",
            resource_id=message.id,
            decision="deny",
            reason=f"topic={message.topic} error={error[:500]}",
        )
        return receipt

    async def _task_identity(self, message: OutboxMessage) -> tuple[str | None, str, str]:
        task_id = message.payload.get("task_id")
        tenant_id = str(message.payload.get("tenant_id") or "")
        user_id = str(message.payload.get("user_id") or "")
        if not task_id or (tenant_id and user_id) or self._sessions is None:
            return (str(task_id) if task_id else None), tenant_id, user_id
        async with self._sessions() as session:
            row = (
                (
                    await session.execute(
                        sa.select(tasks.c.tenant_id, tasks.c.user_id).where(tasks.c.id == task_id)
                    )
                )
                .mappings()
                .first()
            )
        if row is not None:
            tenant_id = tenant_id or str(row["tenant_id"])
            user_id = user_id or str(row["user_id"])
        return str(task_id), tenant_id, user_id

    async def _append_event(
        self, task_id: str, event_type: EventType, payload: dict[str, Any]
    ) -> None:
        if self._sessions is None:
            return
        for _ in range(3):
            try:
                async with self._sessions() as session, session.begin():
                    store = PostgresEventStore(session)
                    seq = await store.latest_seq(task_id)
                    await store.append(task_id, seq, event_type, payload)
                return
            except Exception as exc:  # retry only on sequence contention
                message = str(exc)
                if "Expected event_seq" not in message and "taken by another writer" not in message:
                    raise
        raise RuntimeError("delivery event append lost three sequence races")

    async def _audit_append(
        self,
        *,
        task_id: str | None,
        tenant_id: str,
        user_id: str,
        action: str,
        resource_id: str,
        decision: str,
        reason: str,
    ) -> None:
        if self._audit is None:
            return
        await self._audit.append(
            AuditEntry(
                tenant_id=tenant_id or "system",
                user_id=user_id or "system",
                actor_subject="runtime",
                action=action,
                resource_type="message_delivery",
                resource_id=resource_id,
                decision=decision,
                policy_version="outbox-v1",
                trace_id=task_id or resource_id,
                reason=reason,
            )
        )


__all__ = ["DeliveryRecorder"]
