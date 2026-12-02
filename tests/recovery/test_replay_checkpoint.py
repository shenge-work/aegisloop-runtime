"""Replay must agree with checkpoint-assisted replay, and reject damaged checkpoints."""

import os
from dataclasses import replace

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine

from aegisloop.application.replay import rebuild_state, save_checkpoint
from aegisloop.domain.enums import EventType
from aegisloop.domain.reducer import state_hash
from aegisloop.infrastructure.persistence.checkpoints import (
    InMemoryCheckpointStore,
    PostgresCheckpointStore,
)
from aegisloop.infrastructure.persistence.in_memory import InMemoryEventStore
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")


class _PgEvents:
    def __init__(self, database: PostgresDatabase) -> None:
        self._database = database

    async def append(self, task_id, expected_seq, event_type, payload, fencing_token=0):
        async with self._database.unit_of_work() as uow:
            return await uow.events.append(
                task_id, expected_seq, event_type, payload, fencing_token=fencing_token
            )

    async def stream_after(self, task_id: str, seq: int = 0):
        async with self._database.unit_of_work() as uow:
            events = [event async for event in uow.events.stream_after(task_id, seq)]
        for event in events:
            yield event


@pytest.fixture(params=["memory", "postgres"])
async def env(request):
    if request.param == "memory":
        yield InMemoryEventStore(), InMemoryCheckpointStore()
        return

    if not TEST_DATABASE_URL:
        pytest.skip("AEGISLOOP_TEST_DATABASE_URL is not set; skipping PostgreSQL replay run")

    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    async with engine.begin() as connection:
        await connection.execute(sa.text("TRUNCATE tasks, task_events, task_attempts, checkpoints"))
    await engine.dispose()

    database = PostgresDatabase(TEST_DATABASE_URL)
    try:
        yield _PgEvents(database), PostgresCheckpointStore(database.sessionmaker)
    finally:
        await database.dispose()


async def _seed(events, count: int, start_seq: int = 0, tag: str = "seed") -> None:
    if start_seq == 0:
        await events.append(
            "task-replay",
            0,
            EventType.TASK_CREATED,
            {
                "goal": "replay probe",
                "harness_version": "h1-basic-v1",
                "budget": {"max_tokens": 100},
            },
        )
        start_seq = 1
        count -= 1

    for index in range(count):
        await events.append(
            "task-replay",
            start_seq + index,
            EventType.MODEL_RESULT_COMMITTED,
            {"inline": {tag: index}, "sha256": f"{index:064d}"},
        )


async def test_checkpoint_plus_delta_equals_full_replay(env) -> None:
    events, checkpoints = env
    await _seed(events, count=20)

    base = await rebuild_state(events, checkpoints, "task-replay", "h1-basic-v1")
    assert base.used_checkpoint is False
    await save_checkpoint(checkpoints, base.state)

    await _seed(events, count=10, start_seq=20, tag="after")

    accelerated = await rebuild_state(events, checkpoints, "task-replay", "h1-basic-v1")
    assert accelerated.used_checkpoint is True

    # Force a full replay by invalidating the checkpoint.
    record = await checkpoints.load("task-replay")
    assert record is not None
    await checkpoints.save(replace(record, state_json={}, state_hash="deadbeef"))

    full = await rebuild_state(events, checkpoints, "task-replay", "h1-basic-v1")
    assert full.discarded_checkpoint is True
    assert state_hash(full.state) == state_hash(accelerated.state)
    assert full.state.last_event_seq == 30


async def test_damaged_checkpoint_falls_back_to_full_replay(env) -> None:
    events, checkpoints = env
    await _seed(events, count=10)
    clean = await rebuild_state(events, checkpoints, "task-replay", "h1-basic-v1")
    record = await save_checkpoint(checkpoints, clean.state)

    await checkpoints.save(replace(record, state_json={**record.state_json, "goal": "tampered"}))

    result = await rebuild_state(events, checkpoints, "task-replay", "h1-basic-v1")
    assert result.discarded_checkpoint is True
    assert result.used_checkpoint is False
    assert result.state.goal == "replay probe"
    assert state_hash(result.state) == state_hash(clean.state)


async def test_checkpoint_from_other_harness_is_ignored(env) -> None:
    events, checkpoints = env
    await _seed(events, count=4)
    clean = await rebuild_state(events, checkpoints, "task-replay", "h1-basic-v1")
    record = await save_checkpoint(checkpoints, clean.state)
    await checkpoints.save(replace(record, harness_version="h2-enhanced-v1"))

    result = await rebuild_state(events, checkpoints, "task-replay", "h1-basic-v1")
    assert result.discarded_checkpoint is True
    assert state_hash(result.state) == state_hash(clean.state)
