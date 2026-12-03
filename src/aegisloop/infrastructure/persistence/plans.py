"""Plan request store plus the plan event stream.

Plan events share `task_events` under the synthetic stream id `plan:<id>`; they
never enter the task reducer, but they are append-only and replay-visible.
"""

import asyncio
from dataclasses import replace
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aegisloop.domain.enums import EventType
from aegisloop.domain.plan import PlanProposal, PlanStatus
from aegisloop.infrastructure.persistence.postgres import PostgresEventStore
from aegisloop.infrastructure.persistence.tables import plan_requests


def stream_id(plan_id: str) -> str:
    return f"plan:{plan_id}"


def _plan(row: Any) -> PlanProposal:
    return PlanProposal(
        id=row["id"],
        tenant_id=row["tenant_id"],
        user_id=row["user_id"],
        subject=row["subject"],
        scopes=tuple(row["scopes"]),
        roles=tuple(row["roles"]),
        goal=row["goal"],
        steps=list(row["steps"]),
        status=PlanStatus(row["status"]),
        task_id=row["task_id"],
        result=dict(row["result"]) if row["result"] else None,
        rejection_reason=row["rejection_reason"],
        harness_version=row["harness_version"],
        model_config=dict(row["model_config"]),
        budget=dict(row["budget"]),
        decided_by=row["decided_by"],
        decided_at=row["decided_at"],
        expires_at=row["expires_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class InMemoryPlanStore:
    def __init__(self) -> None:
        self._rows: dict[str, PlanProposal] = {}
        self._events: dict[str, list[dict[str, Any]]] = {}
        self._lock = asyncio.Lock()

    async def add(self, plan: PlanProposal) -> PlanProposal:
        async with self._lock:
            self._rows[plan.id] = plan
            self._events.setdefault(stream_id(plan.id), []).append(
                {"event_type": EventType.PLAN_PROPOSED.value, "payload": {"plan_id": plan.id}}
            )
            return plan

    async def get(self, plan_id: str) -> PlanProposal | None:
        return self._rows.get(plan_id)

    async def save(
        self,
        plan: PlanProposal,
        *,
        event_type: EventType,
        payload: dict[str, Any],
    ) -> PlanProposal:
        async with self._lock:
            self._rows[plan.id] = plan
            self._events.setdefault(stream_id(plan.id), []).append(
                {"event_type": event_type.value, "payload": payload}
            )
            return plan

    async def update(self, plan: PlanProposal) -> PlanProposal:
        async with self._lock:
            self._rows[plan.id] = plan
            return plan

    async def refresh_result(
        self, plan: PlanProposal, *, task_status: str, now: datetime
    ) -> PlanProposal:
        return replace(
            plan,
            result={"task_id": plan.task_id, "status": task_status},
            updated_at=now,
        )

    async def pending(self, *, now: datetime, limit: int = 50) -> list[PlanProposal]:
        return [
            row
            for row in self._rows.values()
            if row.status is PlanStatus.PENDING and row.expires_at <= now
        ][:limit]

    async def list_for(
        self, *, tenant_id: str, user_id: str | None, limit: int
    ) -> list[PlanProposal]:
        rows = [
            row
            for row in self._rows.values()
            if row.tenant_id == tenant_id and (user_id is None or row.user_id == user_id)
        ]
        rows.sort(key=lambda row: row.created_at, reverse=True)
        return rows[:limit]

    async def events(self, plan_id: str) -> list[dict[str, Any]]:
        return list(self._events.get(stream_id(plan_id), []))


class PostgresPlanStore:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    async def add(self, plan: PlanProposal) -> PlanProposal:
        async with self._sessions() as session, session.begin():
            await session.execute(sa.insert(plan_requests).values(**_values(plan)))
            events = PostgresEventStore(session)
            await events.append(
                stream_id(plan.id),
                0,
                EventType.PLAN_PROPOSED,
                {"plan_id": plan.id, "tenant_id": plan.tenant_id, "steps": plan.steps},
            )
        return plan

    async def get(self, plan_id: str) -> PlanProposal | None:
        async with self._sessions() as session:
            row = (
                (
                    await session.execute(
                        sa.select(plan_requests).where(plan_requests.c.id == plan_id)
                    )
                )
                .mappings()
                .first()
            )
            return _plan(row) if row is not None else None

    async def save(
        self,
        plan: PlanProposal,
        *,
        event_type: EventType,
        payload: dict[str, Any],
    ) -> PlanProposal:
        async with self._sessions() as session, session.begin():
            await session.execute(
                sa.update(plan_requests)
                .where(plan_requests.c.id == plan.id)
                .values(**_values(plan))
            )
            events = PostgresEventStore(session)
            seq = await events.latest_seq(stream_id(plan.id))
            await events.append(stream_id(plan.id), seq, event_type, payload)
        return plan

    async def update(self, plan: PlanProposal) -> PlanProposal:
        async with self._sessions() as session, session.begin():
            await session.execute(
                sa.update(plan_requests)
                .where(plan_requests.c.id == plan.id)
                .values(**_values(plan))
            )
        return plan

    async def refresh_result(
        self, plan: PlanProposal, *, task_status: str, now: datetime
    ) -> PlanProposal:
        result = {"task_id": plan.task_id, "status": task_status}
        # The plan's own lifecycle only reaches DISPATCHED; the task status is the
        # execution result and remains visible without mutating plan state.
        updated = replace(plan, result=result, updated_at=now)
        async with self._sessions() as session, session.begin():
            await session.execute(
                sa.update(plan_requests)
                .where(plan_requests.c.id == plan.id)
                .values(result=result, updated_at=now)
            )
        return updated

    async def pending(self, *, now: datetime, limit: int = 50) -> list[PlanProposal]:
        async with self._sessions() as session:
            rows = (
                await session.execute(
                    sa.select(plan_requests)
                    .where(
                        plan_requests.c.status == PlanStatus.PENDING.value,
                        plan_requests.c.expires_at <= now,
                    )
                    .order_by(plan_requests.c.expires_at)
                    .limit(limit)
                )
            ).mappings()
            return [_plan(row) for row in rows]

    async def list_for(
        self, *, tenant_id: str, user_id: str | None, limit: int
    ) -> list[PlanProposal]:
        async with self._sessions() as session:
            query = sa.select(plan_requests).where(plan_requests.c.tenant_id == tenant_id)
            if user_id is not None:
                query = query.where(plan_requests.c.user_id == user_id)
            rows = (
                (
                    await session.execute(
                        query.order_by(plan_requests.c.created_at.desc()).limit(limit)
                    )
                )
                .mappings()
                .all()
            )
            return [_plan(row) for row in rows]

    async def events(self, plan_id: str) -> list[dict[str, Any]]:
        async with self._sessions() as session:
            rows = (
                await session.execute(
                    sa.select(sa.text("event_type"), sa.text("payload"))
                    .select_from(sa.table("task_events"))
                    .where(sa.text("task_id = :id"))
                    .order_by(sa.text("event_seq"))
                    .params(id=stream_id(plan_id))
                )
            ).mappings()
            return [
                {"event_type": row["event_type"], "payload": dict(row["payload"])} for row in rows
            ]


def _values(plan: PlanProposal) -> dict[str, Any]:
    return dict(
        id=plan.id,
        tenant_id=plan.tenant_id,
        user_id=plan.user_id,
        subject=plan.subject,
        scopes=list(plan.scopes),
        roles=list(plan.roles),
        goal=plan.goal,
        steps=plan.steps,
        status=plan.status.value,
        task_id=plan.task_id,
        result=plan.result,
        rejection_reason=plan.rejection_reason,
        harness_version=plan.harness_version,
        model_config=plan.model_config,
        budget=plan.budget,
        decided_by=plan.decided_by,
        decided_at=plan.decided_at,
        expires_at=plan.expires_at,
        created_at=plan.created_at,
        updated_at=plan.updated_at,
    )


__all__ = ["InMemoryPlanStore", "PostgresPlanStore", "stream_id"]
