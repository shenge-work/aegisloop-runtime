"""Periodic queue-depth samples for the worker daemon.

The gauge is process-local transport, but the values come from PostgreSQL: every
sample is a real count of non-terminal tasks grouped by tenant and status.
"""

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aegisloop.observability.telemetry import Telemetry

ACTIVE_STATUSES = ("PENDING", "RUNNING", "WAITING_APPROVAL", "CANCELING")


class QueueDepthMonitor:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        telemetry: Telemetry,
    ) -> None:
        self._sessions = sessionmaker
        self._telemetry = telemetry

    async def counts(self) -> list[tuple[str, str, int]]:
        async with self._sessions() as session:
            rows = (
                await session.execute(
                    sa.text(
                        "SELECT tenant_id, status, count(*) AS tasks FROM tasks "
                        "WHERE status = ANY(:active) GROUP BY tenant_id, status"
                    ),
                    {"active": ACTIVE_STATUSES},
                )
            ).mappings()
            return [(row["tenant_id"], row["status"], int(row["tasks"])) for row in rows]

    async def publish(self) -> int:
        counts = await self.counts()
        for tenant_id, status, value in counts:
            self._telemetry.record_queue_depth(tenant_id=tenant_id, status=status, value=value)
        return sum(value for _, _, value in counts)


__all__ = ["ACTIVE_STATUSES", "QueueDepthMonitor"]
