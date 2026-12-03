"""Expire pending approvals and close the task, so no task waits forever."""

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aegisloop.domain.enums import EventType, TaskStatus
from aegisloop.infrastructure.persistence.postgres import PostgresEventStore
from aegisloop.infrastructure.persistence.projection import PostgresTaskProjector
from aegisloop.infrastructure.persistence.tables import approvals, tasks


class ApprovalSweeper:
    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessionmaker

    async def sweep(self, now: datetime) -> int:
        expired = 0
        async with self._sessions() as session, session.begin():
            rows = (
                (
                    await session.execute(
                        sa.select(approvals.c.id, approvals.c.task_id)
                        .where(
                            approvals.c.status == "PENDING",
                            approvals.c.expires_at <= now,
                        )
                        .order_by(approvals.c.expires_at)
                        .limit(100)
                    )
                )
                .mappings()
                .all()
            )
            for row in rows:
                await session.execute(
                    sa.update(approvals)
                    .where(approvals.c.id == row["id"], approvals.c.status == "PENDING")
                    .values(status="EXPIRED")
                )
                expired += 1
                await self._close_task(session, row["task_id"], now)
        return expired

    async def _close_task(self, session: AsyncSession, task_id: str, now: datetime) -> None:
        task_row = (
            (
                await session.execute(
                    sa.select(tasks.c.status, tasks.c.version).where(tasks.c.id == task_id)
                )
            )
            .mappings()
            .first()
        )
        if task_row is None:
            return
        current = TaskStatus(task_row["status"])
        if current in {TaskStatus.SUCCEEDED, TaskStatus.FAILED, TaskStatus.CANCELED}:
            return
        events = PostgresEventStore(session)
        seq = await events.latest_seq(task_id)
        event = await events.append(
            task_id,
            seq,
            EventType.APPROVAL_EXPIRED,
            {"message": "approval expired before a decision"},
        )
        await PostgresTaskProjector(session).project(
            task_id, event.event_type, event.payload, now=now
        )
