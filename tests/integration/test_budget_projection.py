"""A zero tool budget stops the task before the first side effect, on real PostgreSQL."""

import os
import uuid

import pytest
import sqlalchemy as sa

from aegisloop.domain.enums import EventType, TaskStatus
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from demo.orchestrator import prepare_task, read_evidence
from demo.scenarios import _run_worker

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="AEGISLOOP_TEST_DATABASE_URL is not set"
)


async def _usage_row(url: str, task_id: str) -> dict:
    db = PostgresDatabase(url)
    try:
        async with db.sessionmaker() as session:
            row = (
                (
                    await session.execute(
                        sa.text(
                            "SELECT tokens_used, tool_calls_used, cost_micros "
                            "FROM tasks WHERE id = :id"
                        ),
                        {"id": task_id},
                    )
                )
                .mappings()
                .one()
            )
            return dict(row)
    finally:
        await db.dispose()


async def test_tool_budget_stops_before_any_tool_effect(tmp_path):
    task = await prepare_task(
        TEST_DATABASE_URL,
        f"budget-{uuid.uuid4().hex[:8]}",
        budget={"max_tokens": 2_000, "max_tool_calls": 0},
    )
    result = _run_worker(TEST_DATABASE_URL, task.id, tmp_path / "artifacts")
    assert result.returncode == 2, result.stderr + result.stdout

    evidence = await read_evidence(TEST_DATABASE_URL, task.id)
    assert evidence["state"].status is TaskStatus.FAILED
    assert evidence["state"].failure == {
        "code": "BUDGET_EXHAUSTED",
        "message": "max_tool_calls budget exhausted: used 0 of 0",
    }
    assert evidence["state"].tool_calls == 0
    assert [event.event_type for event in evidence["events"]].count(
        EventType.TOOL_RESULT_COMMITTED
    ) == 0

    usage = await _usage_row(TEST_DATABASE_URL, task.id)
    assert usage["tokens_used"] == 500
    assert usage["tool_calls_used"] == 0
    assert usage["cost_micros"] == 0
