"""Tool invocation stores. Memory for tests, PostgreSQL for the real thing."""

import asyncio
from datetime import datetime, timedelta
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aegisloop.domain.tool import (
    ToolInvocation,
    ToolInvocationStatus,
    idempotency_conflict,
)
from aegisloop.infrastructure.persistence.tables import tool_invocations

_TERMINAL = (ToolInvocationStatus.FAILED,)


def _record(
    key: str,
    request_hash: str,
    status: str,
    attempt_count: int,
    result: dict[str, Any] | None,
    error: dict[str, Any] | None,
    created_at: datetime,
    updated_at: datetime,
) -> ToolInvocation:
    return ToolInvocation(
        key=key,
        request_hash=request_hash,
        status=ToolInvocationStatus(status),
        attempt_count=attempt_count,
        result=result,
        error=error,
        created_at=created_at,
        updated_at=updated_at,
    )


class InMemoryToolInvocationStore:
    def __init__(self) -> None:
        self._rows: dict[str, ToolInvocation] = {}
        self._lock = asyncio.Lock()

    async def begin(
        self, key: str, request_hash: str, *, now: datetime, stale_after_seconds: int
    ) -> tuple[ToolInvocation, bool]:
        async with self._lock:
            row = self._rows.get(key)
            if row is None:
                fresh = _record(key, request_hash, "STARTED", 1, None, None, now, now)
                self._rows[key] = fresh
                return fresh, True
            if row.request_hash != request_hash:
                raise idempotency_conflict(key)
            if row.status is ToolInvocationStatus.SUCCEEDED:
                return row, False
            stale_before = now - timedelta(seconds=stale_after_seconds)
            if row.status is ToolInvocationStatus.STARTED and row.updated_at > stale_before:
                return row, False
            resumed = _record(
                key,
                request_hash,
                "STARTED",
                row.attempt_count + 1,
                row.result,
                row.error,
                row.created_at,
                now,
            )
            self._rows[key] = resumed
            return resumed, True

    async def get(self, key: str) -> ToolInvocation | None:
        return self._rows.get(key)

    async def succeed(self, key: str, result: dict[str, Any], *, now: datetime) -> None:
        async with self._lock:
            row = self._rows[key]
            self._rows[key] = _record(
                key,
                row.request_hash,
                "SUCCEEDED",
                row.attempt_count,
                result,
                None,
                row.created_at,
                now,
            )

    async def fail(self, key: str, error: dict[str, Any], *, now: datetime) -> None:
        async with self._lock:
            row = self._rows[key]
            self._rows[key] = _record(
                key,
                row.request_hash,
                "FAILED",
                row.attempt_count,
                row.result,
                error,
                row.created_at,
                now,
            )

    async def mark_unknown(self, key: str, reason: dict[str, Any], *, now: datetime) -> None:
        async with self._lock:
            row = self._rows[key]
            self._rows[key] = _record(
                key,
                row.request_hash,
                "UNKNOWN",
                row.attempt_count,
                row.result,
                reason,
                row.created_at,
                now,
            )


class PostgresToolInvocationStore:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = session_factory

    @staticmethod
    def _to_record(row: Any) -> ToolInvocation:
        return _record(
            row["idempotency_key"],
            row["request_hash"],
            row["status"],
            row["attempt_count"],
            row["response_json"],
            row["error_json"],
            row["created_at"],
            row["updated_at"],
        )

    async def begin(
        self, key: str, request_hash: str, *, now: datetime, stale_after_seconds: int
    ) -> tuple[ToolInvocation, bool]:
        async with self._sessions() as session, session.begin():
            inserted = await session.execute(
                pg_insert(tool_invocations)
                .values(
                    idempotency_key=key,
                    request_hash=request_hash,
                    status=ToolInvocationStatus.STARTED.value,
                    attempt_count=1,
                    created_at=now,
                    updated_at=now,
                )
                .on_conflict_do_nothing(index_elements=["idempotency_key"])
            )
            if inserted.rowcount:
                return _record(key, request_hash, "STARTED", 1, None, None, now, now), True

            row = (
                (
                    await session.execute(
                        sa.select(tool_invocations).where(tool_invocations.c.idempotency_key == key)
                    )
                )
                .mappings()
                .one()
            )
            if row["request_hash"] != request_hash:
                raise idempotency_conflict(key)
            record = self._to_record(row)
            if record.status is ToolInvocationStatus.SUCCEEDED:
                return record, False

            stale_before = now - timedelta(seconds=stale_after_seconds)
            resumable = (
                record.status in _TERMINAL
                or record.status is ToolInvocationStatus.STARTED
                and record.updated_at <= stale_before
            )
            if not resumable:
                return record, False

            await session.execute(
                sa.update(tool_invocations)
                .where(tool_invocations.c.idempotency_key == key)
                .values(
                    status=ToolInvocationStatus.STARTED.value,
                    attempt_count=record.attempt_count + 1,
                    updated_at=now,
                )
            )
            return (
                _record(
                    key,
                    request_hash,
                    "STARTED",
                    record.attempt_count + 1,
                    record.result,
                    record.error,
                    record.created_at,
                    now,
                ),
                True,
            )

    async def get(self, key: str) -> ToolInvocation | None:
        async with self._sessions() as session:
            row = (
                (
                    await session.execute(
                        sa.select(tool_invocations).where(tool_invocations.c.idempotency_key == key)
                    )
                )
                .mappings()
                .first()
            )
        return None if row is None else self._to_record(row)

    async def succeed(self, key: str, result: dict[str, Any], *, now: datetime) -> None:
        async with self._sessions() as session, session.begin():
            await session.execute(
                sa.update(tool_invocations)
                .where(tool_invocations.c.idempotency_key == key)
                .values(
                    status=ToolInvocationStatus.SUCCEEDED.value,
                    response_json=result,
                    error_json=None,
                    updated_at=now,
                )
            )

    async def fail(self, key: str, error: dict[str, Any], *, now: datetime) -> None:
        async with self._sessions() as session, session.begin():
            await session.execute(
                sa.update(tool_invocations)
                .where(tool_invocations.c.idempotency_key == key)
                .values(
                    status=ToolInvocationStatus.FAILED.value,
                    error_json=error,
                    updated_at=now,
                )
            )

    async def mark_unknown(self, key: str, reason: dict[str, Any], *, now: datetime) -> None:
        async with self._sessions() as session, session.begin():
            await session.execute(
                sa.update(tool_invocations)
                .where(tool_invocations.c.idempotency_key == key)
                .values(
                    status=ToolInvocationStatus.UNKNOWN.value,
                    error_json=reason,
                    updated_at=now,
                )
            )
