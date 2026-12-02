"""Checkpoint persistence: one row per task, replaceable as state advances."""

from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aegisloop.application.ports import CheckpointStore
from aegisloop.domain.models import CheckpointRecord
from aegisloop.infrastructure.persistence.tables import checkpoints


class InMemoryCheckpointStore(CheckpointStore):
    def __init__(self) -> None:
        self._records: dict[str, CheckpointRecord] = {}

    async def load(self, task_id: str) -> CheckpointRecord | None:
        return self._records.get(task_id)

    async def save(self, record: CheckpointRecord) -> None:
        current = self._records.get(record.task_id)
        if current is not None and record.last_event_seq < current.last_event_seq:
            raise ValueError("Checkpoint cannot move backwards")
        self._records[record.task_id] = record


class PostgresCheckpointStore(CheckpointStore):
    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        self._sessionmaker = sessionmaker

    async def load(self, task_id: str) -> CheckpointRecord | None:
        async with self._sessionmaker() as session:
            row = (
                (
                    await session.execute(
                        sa.select(checkpoints).where(checkpoints.c.task_id == task_id)
                    )
                )
                .mappings()
                .first()
            )
        if row is None:
            return None
        return CheckpointRecord(
            task_id=row["task_id"],
            last_event_seq=row["last_event_seq"],
            state_json=dict(row["state_json"]),
            state_hash=row["state_hash"],
            harness_version=row["harness_version"],
            created_at=row["created_at"],
        )

    async def save(self, record: CheckpointRecord) -> None:
        values: dict[str, Any] = {
            "task_id": record.task_id,
            "last_event_seq": record.last_event_seq,
            "state_json": record.state_json,
            "state_hash": record.state_hash,
            "harness_version": record.harness_version,
            "created_at": record.created_at,
        }
        statement = insert(checkpoints).values(**values)
        statement = statement.on_conflict_do_update(
            index_elements=[checkpoints.c.task_id],
            set_={
                "last_event_seq": values["last_event_seq"],
                "state_json": values["state_json"],
                "state_hash": values["state_hash"],
                "harness_version": values["harness_version"],
                "created_at": values["created_at"],
            },
            where=checkpoints.c.last_event_seq <= values["last_event_seq"],
        )
        async with self._sessionmaker() as session, session.begin():
            await session.execute(statement)
