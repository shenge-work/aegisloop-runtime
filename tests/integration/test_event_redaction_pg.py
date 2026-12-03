"""The credential stops at the write boundary: the stored row is already clean."""

import json
import os

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine

from aegisloop.domain.enums import EventType
from aegisloop.domain.models import Task
from aegisloop.domain.redaction import MIN_MAX_PAYLOAD_BYTES, REDACTED
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="AEGISLOOP_TEST_DATABASE_URL is not set; skipping PostgreSQL integration tests",
)


@pytest.fixture
async def database():
    assert TEST_DATABASE_URL is not None
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    async with engine.begin() as connection:
        await connection.execute(sa.text("TRUNCATE tasks, task_events"))
    await engine.dispose()

    db = PostgresDatabase(TEST_DATABASE_URL, max_payload_bytes=MIN_MAX_PAYLOAD_BYTES)
    try:
        yield db
    finally:
        await db.dispose()


def _task() -> Task:
    return Task(
        tenant_id="tenant-a",
        user_id="user-a",
        goal="redaction probe",
        harness_version="h1-basic-v1",
        model_config={"provider": "fake"},
        budget={"max_tokens": 10},
    )


async def test_secret_and_oversize_are_cut_before_the_row_exists(
    database: PostgresDatabase,
) -> None:
    task = _task()
    async with database.unit_of_work() as uow:
        await uow.tasks.add(task, "redaction-1")
        written = await uow.events.append(
            task.id,
            0,
            EventType.TOOL_RESULT_COMMITTED,
            {
                "tool": "http.get",
                "headers": {"Authorization": "Bearer abcdefgh12345678"},
                "result": "sk-abcdefgh12345678",
                "output": "x" * 20_000,
            },
        )

    # What the writer got back is what the reader will see, so live state and
    # replay can never disagree.
    assert written.payload["result"] == REDACTED
    assert written.payload["headers"]["Authorization"] == f"Bearer {REDACTED}"
    assert "truncated" in written.payload["output"]

    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    try:
        async with engine.connect() as connection:
            row = (
                await connection.execute(
                    sa.text("SELECT payload FROM task_events WHERE task_id = :task_id"),
                    {"task_id": task.id},
                )
            ).scalar_one()
    finally:
        await engine.dispose()

    assert row["result"] == REDACTED
    assert row["headers"]["Authorization"] == f"Bearer {REDACTED}"
    assert "sk-abcdefgh12345678" not in json.dumps(row, ensure_ascii=False)
    size = len(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    assert size <= MIN_MAX_PAYLOAD_BYTES

    async with database.unit_of_work() as uow:
        replayed = [event async for event in uow.events.stream_after(task.id, 0)]
    assert replayed[0].payload == written.payload
