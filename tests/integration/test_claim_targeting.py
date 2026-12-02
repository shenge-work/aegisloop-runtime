"""A worker must only claim the attempt of the task it was started for."""

import os
import uuid

import pytest
import sqlalchemy as sa

from aegisloop.domain.models import utc_now
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from demo.orchestrator import prepare_task

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="AEGISLOOP_TEST_DATABASE_URL is not set"
)


async def test_claim_task_leaves_other_tasks_queued():
    first = await prepare_task(
        TEST_DATABASE_URL, f"claim-{uuid.uuid4().hex[:8]}", approve_write=False
    )
    second = await prepare_task(
        TEST_DATABASE_URL, f"claim-{uuid.uuid4().hex[:8]}", approve_write=False
    )
    db = PostgresDatabase(TEST_DATABASE_URL)
    try:
        attempt = await db.attempt_queue.claim_task(
            first.id, "targeted-worker", now=utc_now(), lease_seconds=30
        )
        assert attempt is not None
        assert attempt.task_id == first.id

        async with db.sessionmaker() as session:
            status = (
                await session.execute(
                    sa.text("SELECT status FROM task_attempts WHERE task_id = :task"),
                    {"task": second.id},
                )
            ).scalar_one()
        assert status == "QUEUED"

        again = await db.attempt_queue.claim_task(
            first.id, "another-worker", now=utc_now(), lease_seconds=30
        )
        assert again is None
    finally:
        await db.dispose()
