"""PostgreSQL adapters: transactional task and event persistence.

One UnitOfWork owns one session and one transaction. Task state and events commit or
roll back together, so a crash between the two never leaves a task without its
creation event.
"""

from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from aegisloop.application.ports import UnitOfWork
from aegisloop.domain.enums import EventType, TaskStatus
from aegisloop.domain.errors import Conflict
from aegisloop.domain.models import Task, TaskEvent
from aegisloop.infrastructure.persistence.tables import task_events, tasks


class PostgresTaskRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, task: Task, client_request_id: str) -> None:
        try:
            await self._session.execute(
                sa.insert(tasks).values(
                    id=task.id,
                    tenant_id=task.tenant_id,
                    user_id=task.user_id,
                    goal=task.goal,
                    status=task.status.value,
                    harness_version=task.harness_version,
                    model_config=task.model_config,
                    budget=task.budget,
                    version=task.version,
                    created_at=task.created_at,
                    updated_at=task.updated_at,
                    client_request_id=client_request_id,
                )
            )
        except IntegrityError as exc:
            raise Conflict("Task or client_request_id already exists") from exc

    async def get(self, task_id: str) -> Task | None:
        row = (
            (await self._session.execute(sa.select(tasks).where(tasks.c.id == task_id)))
            .mappings()
            .first()
        )
        return _task_from_row(row) if row is not None else None

    async def get_by_client_request_id(
        self, tenant_id: str, user_id: str, client_request_id: str
    ) -> Task | None:
        query = sa.select(tasks).where(
            tasks.c.tenant_id == tenant_id,
            tasks.c.user_id == user_id,
            tasks.c.client_request_id == client_request_id,
        )
        row = (await self._session.execute(query)).mappings().first()
        return _task_from_row(row) if row is not None else None

    async def save(self, task: Task, expected_version: int) -> Task:
        result = await self._session.execute(
            sa.update(tasks)
            .where(tasks.c.id == task.id, tasks.c.version == expected_version)
            .values(
                status=task.status.value,
                goal=task.goal,
                harness_version=task.harness_version,
                model_config=task.model_config,
                budget=task.budget,
                updated_at=task.updated_at,
                version=expected_version + 1,
            )
        )
        if result.rowcount == 0:
            raise Conflict("Task was modified concurrently")
        return replace(task, version=expected_version + 1)


class PostgresEventStore:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def append(
        self,
        task_id: str,
        expected_seq: int,
        event_type: EventType,
        payload: dict[str, Any],
        fencing_token: int = 0,
    ) -> TaskEvent:
        actual = await self.latest_seq(task_id)
        if actual != expected_seq:
            raise Conflict(f"Expected event_seq {expected_seq}, actual {actual}")

        event = TaskEvent(
            task_id=task_id,
            event_seq=expected_seq + 1,
            event_type=event_type,
            payload=payload,
            fencing_token=fencing_token,
        )
        try:
            await self._session.execute(
                sa.insert(task_events).values(
                    task_id=event.task_id,
                    event_seq=event.event_seq,
                    event_id=event.event_id,
                    event_type=event.event_type.value,
                    payload=event.payload,
                    schema_version=event.schema_version,
                    fencing_token=event.fencing_token,
                    created_at=event.created_at,
                )
            )
        except IntegrityError as exc:
            raise Conflict("Event sequence was taken by another writer") from exc
        return event

    async def stream_after(self, task_id: str, seq: int = 0) -> AsyncIterator[TaskEvent]:
        rows = (
            (
                await self._session.execute(
                    sa.select(task_events)
                    .where(task_events.c.task_id == task_id, task_events.c.event_seq > seq)
                    .order_by(task_events.c.event_seq)
                )
            )
            .mappings()
            .all()
        )
        for row in rows:
            yield _event_from_row(row)

    async def latest_seq(self, task_id: str) -> int:
        value = (
            await self._session.execute(
                sa.select(sa.func.coalesce(sa.func.max(task_events.c.event_seq), 0)).where(
                    task_events.c.task_id == task_id
                )
            )
        ).scalar_one()
        return int(value)


class PostgresUnitOfWork(UnitOfWork):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._transaction: Any = None
        self.tasks: PostgresTaskRepository
        self.events: PostgresEventStore

    async def __aenter__(self) -> UnitOfWork:
        self._transaction = await self._session.begin()
        self.tasks = PostgresTaskRepository(self._session)
        self.events = PostgresEventStore(self._session)
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> bool:
        assert self._transaction is not None
        if exc_type is not None:
            await self._transaction.rollback()
        else:
            await self._transaction.commit()
        return False


class PostgresDatabase:
    def __init__(self, url: str) -> None:
        self._engine = create_async_engine(url, pool_pre_ping=True)
        self._sessionmaker = async_sessionmaker(self._engine, expire_on_commit=False)

    def unit_of_work(self) -> PostgresUnitOfWork:
        return PostgresUnitOfWork(self._sessionmaker())

    async def ping(self) -> None:
        async with self._engine.connect() as connection:
            await connection.execute(sa.text("SELECT 1"))

    async def dispose(self) -> None:
        await self._engine.dispose()


def _task_from_row(row: Any) -> Task:
    return Task(
        id=row["id"],
        tenant_id=row["tenant_id"],
        user_id=row["user_id"],
        goal=row["goal"],
        harness_version=row["harness_version"],
        model_config=dict(row["model_config"]),
        budget=dict(row["budget"]),
        status=TaskStatus(row["status"]),
        version=row["version"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _event_from_row(row: Any) -> TaskEvent:
    return TaskEvent(
        task_id=row["task_id"],
        event_seq=row["event_seq"],
        event_id=row["event_id"],
        event_type=EventType(row["event_type"]),
        payload=dict(row["payload"]),
        schema_version=row["schema_version"],
        fencing_token=row["fencing_token"],
        created_at=row["created_at"],
    )
