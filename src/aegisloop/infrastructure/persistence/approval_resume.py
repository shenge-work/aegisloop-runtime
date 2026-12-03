"""Wake a task whose approval has been decided.

The decision itself is a control-plane event, not a worker step: a fresh attempt is
enqueued after `APPROVAL_DECIDED` is committed. If an open attempt still exists
(the worker has not finished releasing its lease), it is reset to QUEUED instead of
inserted twice; the claim path bumps the fencing token, so the old holder cannot
commit after the wake-up.
"""

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aegisloop.domain.approval import Approval
from aegisloop.domain.enums import AttemptStatus, EventType, TaskStatus
from aegisloop.domain.errors import Conflict
from aegisloop.domain.models import utc_now
from aegisloop.infrastructure.persistence.postgres import (
    PostgresAttemptQueue,
    PostgresEventStore,
)
from aegisloop.infrastructure.persistence.projection import PostgresTaskProjector
from aegisloop.infrastructure.persistence.tables import task_attempts, tasks

_OPEN = [AttemptStatus.QUEUED.value, AttemptStatus.LEASED.value, AttemptStatus.RUNNING.value]


class PostgresApprovalResumer:
    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessionmaker

    async def resume(self, approval: Approval, approved: bool, message: str = "") -> None:
        async with self._sessions() as session, session.begin():
            status = (
                await session.execute(
                    sa.select(tasks.c.status).where(tasks.c.id == approval.task_id)
                )
            ).scalar_one_or_none()
            if status is None or status != TaskStatus.WAITING_APPROVAL.value:
                return
            events = PostgresEventStore(session)
            seq = await events.latest_seq(approval.task_id)
            event = await events.append(
                approval.task_id,
                seq,
                EventType.APPROVAL_DECIDED,
                {
                    "approval_id": approval.id,
                    "approved": approved,
                    "message": message,
                },
            )
            await PostgresTaskProjector(session).project(
                approval.task_id, event.event_type, event.payload, now=utc_now()
            )
            if approved:
                # A savepoint keeps the failed insert from poisoning the outer transaction.
                try:
                    async with session.begin_nested():
                        await PostgresAttemptQueue(self._sessions, session=session).enqueue(
                            approval.task_id
                        )
                except Conflict:
                    await _wake(session, approval.task_id, utc_now())


async def _wake(session: AsyncSession, task_id: str, now: datetime) -> None:
    await session.execute(
        sa.update(task_attempts)
        .where(task_attempts.c.task_id == task_id, task_attempts.c.status.in_(_OPEN))
        .values(
            status=AttemptStatus.QUEUED.value,
            available_at=now,
            lease_owner=None,
            lease_expires_at=None,
        )
    )


__all__ = ["PostgresApprovalResumer"]
