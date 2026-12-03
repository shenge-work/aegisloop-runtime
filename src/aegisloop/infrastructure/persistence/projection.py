"""Task read-model projection.

The event log stays the source of truth. This projector keeps the queryable task row
in step with committed events, using the same session and therefore the same
transaction as the append. If the append rolls back, the row rolls back with it.
"""

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from aegisloop.domain.enums import EventType, TaskStatus
from aegisloop.domain.errors import Conflict, ResourceNotFound
from aegisloop.domain.state_machine import next_task_status
from aegisloop.infrastructure.persistence.tables import tasks


class PostgresTaskProjector:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def project(
        self,
        task_id: str,
        event_type: EventType,
        payload: dict,
        *,
        now: datetime,
    ) -> None:
        row = (
            (
                await self._session.execute(
                    sa.select(tasks.c.status, tasks.c.version)
                    .where(tasks.c.id == task_id)
                    .with_for_update()
                )
            )
            .mappings()
            .first()
        )
        if row is None:
            raise ResourceNotFound(f"task {task_id}")

        current = TaskStatus(row["status"])
        target = next_task_status(current, event_type, payload)
        tokens, cost = _usage_delta(event_type, payload)
        tools = 1 if event_type is EventType.TOOL_RESULT_COMMITTED else 0
        if target is current and not (tokens or cost or tools):
            return

        values: dict = {"updated_at": now}
        if target is not current:
            values["status"] = target.value
            values["version"] = row["version"] + 1
        if tokens:
            values["tokens_used"] = tasks.c.tokens_used + tokens
        if cost:
            values["cost_micros"] = tasks.c.cost_micros + cost
        if tools:
            values["tool_calls_used"] = tasks.c.tool_calls_used + tools

        result = await self._session.execute(
            sa.update(tasks)
            .where(tasks.c.id == task_id, tasks.c.version == row["version"])
            .values(**values)
        )
        if result.rowcount != 1:
            raise Conflict(f"task {task_id} changed while projecting {event_type.value}")


def _usage_delta(event_type: EventType, payload: dict) -> tuple[int, int]:
    if event_type is not EventType.MODEL_RESULT_COMMITTED:
        return 0, 0
    usage = payload.get("usage")
    if not isinstance(usage, dict):
        return 0, 0
    total = _as_int(usage.get("total_tokens"))
    if total == 0:
        total = _as_int(usage.get("input_tokens")) + _as_int(usage.get("output_tokens"))
    if total == 0:
        total = _as_int(usage.get("prompt_tokens")) + _as_int(usage.get("completion_tokens"))
    return total, _as_int(usage.get("cost_micros"))


def _as_int(value: object) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0
