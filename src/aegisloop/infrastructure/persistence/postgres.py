"""PostgreSQL adapters: transactional task and event persistence.

One UnitOfWork owns one session and one transaction. Task state and events commit or
roll back together, so a crash between the two never leaves a task without its
creation event.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from aegisloop.application.ports import UnitOfWork
from aegisloop.domain.enums import AttemptStatus, EventType, TaskStatus
from aegisloop.domain.errors import Conflict, StaleFencingToken
from aegisloop.domain.models import Attempt, Task, TaskEvent, utc_now
from aegisloop.domain.redaction import sanitize_event_payload
from aegisloop.infrastructure.persistence.outbox import PostgresOutboxStore
from aegisloop.infrastructure.persistence.tables import task_attempts, task_events, tasks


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

    async def count_active(self) -> int:
        # Serialize admission checks across processes. The lock is released at
        # transaction end, after the task insert, so two creates cannot both see
        # "one slot left".
        await self._session.execute(
            sa.text("SELECT pg_advisory_xact_lock(hashtext('aegisloop:admission'))")
        )
        active = ("PENDING", "RUNNING", "WAITING_APPROVAL", "CANCELING")
        return int(
            (
                await self._session.execute(
                    sa.text("SELECT count(*) FROM tasks WHERE status = ANY(:active)"),
                    {"active": active},
                )
            ).scalar_one()
        )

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
    def __init__(self, session: AsyncSession, max_payload_bytes: int | None = None) -> None:
        self._session = session
        self._max_payload_bytes = max_payload_bytes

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
            payload=sanitize_event_payload(payload, max_bytes=self._max_payload_bytes),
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
    def __init__(
        self,
        session: AsyncSession,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        max_payload_bytes: int | None = None,
    ) -> None:
        self._session = session
        self._session_factory = session_factory
        self._max_payload_bytes = max_payload_bytes
        self._transaction: Any = None
        self.tasks: PostgresTaskRepository
        self.events: PostgresEventStore
        self.outbox: PostgresOutboxStore

    async def __aenter__(self) -> UnitOfWork:
        self._transaction = await self._session.begin()
        self.tasks = PostgresTaskRepository(self._session)
        self.events = PostgresEventStore(self._session, max_payload_bytes=self._max_payload_bytes)
        self.outbox = PostgresOutboxStore(self._session_factory, session=self._session)
        self.attempts = PostgresAttemptQueue(self._session_factory, session=self._session)
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> bool:
        assert self._transaction is not None
        if exc_type is not None:
            await self._transaction.rollback()
        else:
            await self._transaction.commit()
        return False


class PostgresDatabase:
    def __init__(self, url: str, max_payload_bytes: int | None = None) -> None:
        self._engine = create_async_engine(url, pool_pre_ping=True)
        self._sessionmaker = async_sessionmaker(self._engine, expire_on_commit=False)
        self._max_payload_bytes = max_payload_bytes

    @property
    def sessionmaker(self) -> async_sessionmaker[AsyncSession]:
        return self._sessionmaker

    @property
    def attempt_queue(self) -> "PostgresAttemptQueue":
        return PostgresAttemptQueue(self._sessionmaker)

    def unit_of_work(self) -> PostgresUnitOfWork:
        return PostgresUnitOfWork(
            self._sessionmaker(),
            self._sessionmaker,
            max_payload_bytes=self._max_payload_bytes,
        )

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


_CLAIM_SQL = sa.text(
    """
    WITH candidate AS (
        SELECT a.id, a.task_id, a.priority
        FROM task_attempts AS a
        LEFT JOIN tasks AS t ON t.id = a.task_id
        WHERE a.status IN ('QUEUED', 'RETRY_SCHEDULED')
          AND a.available_at <= :now_tolerance
          AND (a.lease_expires_at IS NULL OR a.lease_expires_at <= :now)
          AND COALESCE(t.status, '') NOT IN ('CANCELED', 'CANCELING')
        ORDER BY (
            SELECT count(*) FROM task_attempts AS peer
            JOIN tasks AS pt ON pt.id = peer.task_id
            WHERE pt.tenant_id = t.tenant_id
              AND peer.status IN ('LEASED', 'RUNNING')
        ) ASC,
        a.priority DESC, a.available_at, a.created_at
        FOR UPDATE OF a SKIP LOCKED
        LIMIT 1
    )
    UPDATE task_attempts AS target
    SET status = 'LEASED',
        lease_owner = :worker_id,
        lease_expires_at = :expires_at,
        fencing_token = (
            SELECT COALESCE(MAX(peer.fencing_token), 0) + 1
            FROM task_attempts AS peer
            WHERE peer.task_id = candidate.task_id
        )
    FROM candidate
    WHERE target.id = candidate.id
    RETURNING target.id, target.task_id, target.status, target.available_at,
              target.lease_owner, target.lease_expires_at, target.fencing_token,
              target.retry_count, target.priority, target.created_at
    """
)

_CLAIM_TASK_SQL = sa.text(
    """
    WITH candidate AS (
        SELECT id, task_id
        FROM task_attempts
        WHERE task_id = :task_id
          AND status IN ('QUEUED', 'RETRY_SCHEDULED')
          AND available_at <= :now_tolerance
          AND (lease_expires_at IS NULL OR lease_expires_at <= :now)
        ORDER BY available_at, created_at
        FOR UPDATE SKIP LOCKED
        LIMIT 1
    )
    UPDATE task_attempts AS target
    SET status = 'LEASED',
        lease_owner = :worker_id,
        lease_expires_at = :expires_at,
        fencing_token = (
            SELECT COALESCE(MAX(peer.fencing_token), 0) + 1
            FROM task_attempts AS peer
            WHERE peer.task_id = candidate.task_id
        )
    FROM candidate
    WHERE target.id = candidate.id
    RETURNING target.id, target.task_id, target.status, target.available_at,
              target.lease_owner, target.lease_expires_at, target.fencing_token,
              target.retry_count, target.created_at
    """
)

_REAP_SQL = sa.text(
    """
    UPDATE task_attempts
    SET status = 'RETRY_SCHEDULED',
        lease_owner = NULL,
        lease_expires_at = NULL,
        available_at = :now,
        retry_count = retry_count + 1
    WHERE status IN ('LEASED', 'RUNNING')
      AND lease_expires_at IS NOT NULL
      AND lease_expires_at < :now
    """
)


class PostgresAttemptQueue:
    """Lease queue backed by PostgreSQL row locks and a per-task fencing counter."""

    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        *,
        session: AsyncSession | None = None,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._session = session

    @asynccontextmanager
    async def _scope(self) -> AsyncIterator[AsyncSession]:
        """Join the caller's transaction when bound; otherwise open a short one."""
        if self._session is not None:
            yield self._session
            return
        async with self._sessionmaker() as session, session.begin():
            yield session

    async def enqueue(
        self, task_id: str, available_at: datetime | None = None, priority: int = 0
    ) -> Attempt:
        attempt = Attempt(
            task_id=task_id, available_at=available_at or utc_now(), priority=priority
        )
        try:
            async with self._scope() as session:
                await session.execute(
                    sa.insert(task_attempts).values(
                        id=attempt.id,
                        task_id=task_id,
                        status=attempt.status.value,
                        available_at=attempt.available_at,
                        lease_owner=None,
                        lease_expires_at=None,
                        fencing_token=0,
                        retry_count=0,
                        priority=attempt.priority,
                        created_at=attempt.created_at,
                    )
                )
        except IntegrityError as exc:
            raise Conflict(f"task {task_id} already has an open attempt") from exc
        return attempt

    async def claim(self, worker_id: str, *, now: datetime, lease_seconds: int) -> Attempt | None:
        expires_at = now + timedelta(seconds=lease_seconds)
        async with self._scope() as session:
            row = (
                (
                    await session.execute(
                        _CLAIM_SQL,
                        {
                            "now": now,
                            "now_tolerance": now + timedelta(seconds=1),
                            "worker_id": worker_id,
                            "expires_at": expires_at,
                        },
                    )
                )
                .mappings()
                .first()
            )
        return _attempt_from_row(row) if row is not None else None

    async def claim_task(
        self, task_id: str, worker_id: str, *, now: datetime, lease_seconds: int
    ) -> Attempt | None:
        """Claim only this task's attempt; never take or complete another task's work."""
        expires_at = now + timedelta(seconds=lease_seconds)
        async with self._scope() as session:
            row = (
                (
                    await session.execute(
                        _CLAIM_TASK_SQL,
                        {
                            "task_id": task_id,
                            "now": now,
                            "now_tolerance": now + timedelta(seconds=1),
                            "worker_id": worker_id,
                            "expires_at": expires_at,
                        },
                    )
                )
                .mappings()
                .first()
            )
        return _attempt_from_row(row) if row is not None else None

    async def mark_running(
        self, attempt_id: str, worker_id: str, fencing_token: int, *, now: datetime
    ) -> bool:
        statement = (
            sa.update(task_attempts)
            .where(
                task_attempts.c.id == attempt_id,
                task_attempts.c.lease_owner == worker_id,
                task_attempts.c.fencing_token == fencing_token,
                task_attempts.c.status.in_(
                    [AttemptStatus.LEASED.value, AttemptStatus.RUNNING.value]
                ),
                task_attempts.c.lease_expires_at > now,
            )
            .values(status=AttemptStatus.RUNNING.value)
        )
        async with self._scope() as session:
            result = await session.execute(statement)
        return result.rowcount == 1

    async def heartbeat(
        self,
        attempt_id: str,
        worker_id: str,
        fencing_token: int,
        *,
        now: datetime,
        lease_seconds: int,
    ) -> bool:
        statement = (
            sa.update(task_attempts)
            .where(
                task_attempts.c.id == attempt_id,
                task_attempts.c.lease_owner == worker_id,
                task_attempts.c.fencing_token == fencing_token,
                task_attempts.c.status.in_(
                    [AttemptStatus.LEASED.value, AttemptStatus.RUNNING.value]
                ),
                task_attempts.c.lease_expires_at > now,
            )
            .values(
                lease_expires_at=now + timedelta(seconds=lease_seconds),
                last_heartbeat_at=now,
            )
        )
        async with self._scope() as session:
            result = await session.execute(statement)
        return result.rowcount == 1

    async def complete(self, attempt_id: str, worker_id: str, fencing_token: int) -> bool:
        statement = (
            sa.update(task_attempts)
            .where(
                task_attempts.c.id == attempt_id,
                task_attempts.c.lease_owner == worker_id,
                task_attempts.c.fencing_token == fencing_token,
                task_attempts.c.status.in_(
                    [AttemptStatus.LEASED.value, AttemptStatus.RUNNING.value]
                ),
            )
            .values(status=AttemptStatus.COMPLETED.value)
        )
        async with self._scope() as session:
            result = await session.execute(statement)
        return result.rowcount == 1

    async def reap(self, *, now: datetime) -> int:
        async with self._scope() as session:
            result = await session.execute(_REAP_SQL, {"now": now})
        return result.rowcount or 0

    async def open_count(self, task_id: str) -> int:
        statement = (
            sa.select(sa.func.count())
            .select_from(task_attempts)
            .where(
                task_attempts.c.task_id == task_id,
                task_attempts.c.status.in_(
                    [
                        AttemptStatus.QUEUED.value,
                        AttemptStatus.RETRY_SCHEDULED.value,
                        AttemptStatus.LEASED.value,
                        AttemptStatus.RUNNING.value,
                    ]
                ),
            )
        )
        async with self._sessionmaker() as session:
            count = (await session.execute(statement)).scalar_one()
        return int(count)

    async def cancel_for_task(self, task_id: str) -> int:
        statement = (
            sa.update(task_attempts)
            .where(
                task_attempts.c.task_id == task_id,
                task_attempts.c.status.in_(
                    [
                        AttemptStatus.QUEUED.value,
                        AttemptStatus.RETRY_SCHEDULED.value,
                        AttemptStatus.LEASED.value,
                        AttemptStatus.RUNNING.value,
                    ]
                ),
            )
            .values(
                status=AttemptStatus.CANCELED.value,
                lease_owner=None,
                lease_expires_at=None,
            )
        )
        async with self._scope() as session:
            result = await session.execute(statement)
        return result.rowcount or 0

    async def verify(
        self, attempt_id: str, worker_id: str, fencing_token: int, *, now: datetime
    ) -> None:
        async with self._sessionmaker() as session:
            row = (
                (
                    await session.execute(
                        sa.select(
                            task_attempts.c.status,
                            task_attempts.c.lease_owner,
                            task_attempts.c.fencing_token,
                            task_attempts.c.lease_expires_at,
                        ).where(task_attempts.c.id == attempt_id)
                    )
                )
                .mappings()
                .first()
            )
        if (
            row is None
            or row["status"] not in {AttemptStatus.LEASED.value, AttemptStatus.RUNNING.value}
            or row["lease_owner"] != worker_id
            or row["fencing_token"] != fencing_token
            or row["lease_expires_at"] is None
            or now >= row["lease_expires_at"]
        ):
            raise StaleFencingToken("Lease owner, fencing token or expiry check failed")


def _attempt_from_row(row: Any) -> Attempt:
    return Attempt(
        id=row["id"],
        task_id=row["task_id"],
        status=AttemptStatus(row["status"]),
        available_at=row["available_at"],
        lease_owner=row["lease_owner"],
        lease_expires_at=row["lease_expires_at"],
        fencing_token=row["fencing_token"],
        retry_count=row["retry_count"],
        priority=row.get("priority", 0),
        created_at=row["created_at"],
    )
