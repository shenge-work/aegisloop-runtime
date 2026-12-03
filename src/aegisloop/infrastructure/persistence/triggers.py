"""Trigger store: schedule rows are advanced guardedly so ticks stay idempotent."""

from datetime import datetime, timedelta
from typing import Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aegisloop.domain.models import utc_now
from aegisloop.domain.trigger import Trigger, TriggerKind
from aegisloop.infrastructure.persistence.tables import task_triggers


class PostgresTriggerStore:
    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessionmaker

    async def add(self, trigger: Trigger) -> Trigger:
        async with self._sessions() as session, session.begin():
            await session.execute(
                sa.insert(task_triggers).values(
                    id=trigger.id,
                    tenant_id=trigger.tenant_id,
                    user_id=trigger.user_id,
                    goal=trigger.goal,
                    kind=trigger.kind.value,
                    interval_seconds=trigger.interval_seconds,
                    next_run_at=trigger.next_run_at,
                    enabled=trigger.enabled,
                    harness_version=trigger.harness_version,
                    model_config=trigger.model_config,
                    budget=trigger.budget,
                    scopes=list(trigger.scopes),
                    created_at=trigger.created_at,
                    updated_at=trigger.updated_at,
                )
            )
        return trigger

    async def list_for_tenant(self, tenant_id: str) -> list[Trigger]:
        async with self._sessions() as session:
            rows = (
                (
                    await session.execute(
                        sa.select(task_triggers)
                        .where(task_triggers.c.tenant_id == tenant_id)
                        .order_by(task_triggers.c.created_at)
                    )
                )
                .mappings()
                .all()
            )
        return [_from_row(row) for row in rows]

    async def get(self, trigger_id: str) -> Trigger | None:
        async with self._sessions() as session:
            row = (
                (
                    await session.execute(
                        sa.select(task_triggers).where(task_triggers.c.id == trigger_id)
                    )
                )
                .mappings()
                .first()
            )
        return _from_row(row) if row is not None else None

    async def delete(self, tenant_id: str, trigger_id: str) -> bool:
        async with self._sessions() as session, session.begin():
            result = await session.execute(
                sa.delete(task_triggers).where(
                    task_triggers.c.id == trigger_id, task_triggers.c.tenant_id == tenant_id
                )
            )
        return bool(result.rowcount)

    async def due(self, now: datetime, *, limit: int = 50) -> list[Trigger]:
        async with self._sessions() as session:
            rows = (
                (
                    await session.execute(
                        sa.select(task_triggers)
                        .where(
                            task_triggers.c.enabled.is_(True),
                            task_triggers.c.next_run_at <= now,
                        )
                        .order_by(task_triggers.c.next_run_at)
                        .limit(limit)
                    )
                )
                .mappings()
                .all()
            )
        return [_from_row(row) for row in rows]

    async def advance(self, trigger: Trigger, *, expected: datetime) -> bool:
        """Move the schedule forward only if nobody else already moved it."""

        now = utc_now()
        enabled = trigger.kind is not TriggerKind.ONCE and trigger.enabled
        next_run = expected + timedelta(seconds=trigger.interval_seconds)
        async with self._sessions() as session, session.begin():
            result = await session.execute(
                sa.update(task_triggers)
                .where(task_triggers.c.id == trigger.id, task_triggers.c.next_run_at == expected)
                .values(next_run_at=next_run, enabled=enabled, updated_at=now)
            )
        return bool(result.rowcount)


class InMemoryTriggerStore:
    def __init__(self) -> None:
        self._triggers: dict[str, Trigger] = {}

    async def add(self, trigger: Trigger) -> Trigger:
        self._triggers[trigger.id] = trigger
        return trigger

    async def list_for_tenant(self, tenant_id: str) -> list[Trigger]:
        return [t for t in self._triggers.values() if t.tenant_id == tenant_id]

    async def get(self, trigger_id: str) -> Trigger | None:
        return self._triggers.get(trigger_id)

    async def delete(self, tenant_id: str, trigger_id: str) -> bool:
        trigger = self._triggers.get(trigger_id)
        if trigger is None or trigger.tenant_id != tenant_id:
            return False
        del self._triggers[trigger_id]
        return True

    async def due(self, now: datetime, *, limit: int = 50) -> list[Trigger]:
        candidates = [
            trigger
            for trigger in self._triggers.values()
            if trigger.enabled and trigger.next_run_at <= now
        ]
        return sorted(candidates, key=lambda trigger: trigger.next_run_at)[:limit]

    async def advance(self, trigger: Trigger, *, expected: datetime) -> bool:
        current = self._triggers.get(trigger.id)
        if current is None or current.next_run_at != expected:
            return False
        current.next_run_at = expected + timedelta(seconds=trigger.interval_seconds)
        if trigger.kind is TriggerKind.ONCE:
            current.enabled = False
        return True


def _from_row(row: Any) -> Trigger:
    return Trigger(
        id=row["id"],
        tenant_id=row["tenant_id"],
        user_id=row["user_id"],
        goal=row["goal"],
        scopes=tuple(row["scopes"] or ()),
        kind=TriggerKind(row["kind"]),
        interval_seconds=row["interval_seconds"],
        next_run_at=row["next_run_at"],
        enabled=row["enabled"],
        harness_version=row["harness_version"],
        model_config=dict(row["model_config"] or {}),
        budget=dict(row["budget"] or {}),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


__all__ = ["InMemoryTriggerStore", "PostgresTriggerStore"]
