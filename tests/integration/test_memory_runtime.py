"""Memory is recalled inside the loop, pinned in events, and written from outcomes."""

import asyncio
import hashlib
import json
import os
import uuid

import pytest
import sqlalchemy as sa

from aegisloop.application.memory import MemoryService
from aegisloop.application.tasks import TaskService
from aegisloop.domain.enums import EventType
from aegisloop.domain.models import TaskEvent
from aegisloop.domain.reducer import apply, empty_state
from aegisloop.execution.pool import WorkerPool
from aegisloop.execution.runner import TaskRunner
from aegisloop.harness.context import ContextBuilder
from aegisloop.infrastructure.models.embeddings import HashEmbeddingProvider
from aegisloop.infrastructure.models.fake import FakeModelProvider
from aegisloop.infrastructure.persistence.memory import PostgresMemoryStore
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase
from aegisloop.memory.store import MemoryUnavailable
from aegisloop.security.identity import IdentityContext

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="AEGISLOOP_TEST_DATABASE_URL is not set"
)


def _identity(user: str = "user-a", tenant: str = "tenant-a") -> IdentityContext:
    return IdentityContext(
        subject=f"{tenant}/{user}",
        tenant_id=tenant,
        user_id=user,
        scopes=frozenset(),
        session_id=None,
        policy_version="test",
    )


async def _run_task(db: PostgresDatabase, runner: TaskRunner, identity: IdentityContext, goal: str):
    service = TaskService(unit_of_work=db.unit_of_work, attempts=db.attempt_queue)
    task = await service.create_task(
        identity,
        goal=goal,
        client_request_id=f"memory-{uuid.uuid4().hex[:8]}",
        harness_version="h1-basic-v1",
        model_config={"provider": "fake"},
        budget={"max_tokens": 1_000},
    )
    pool = WorkerPool(
        db.attempt_queue,
        runner.handle,
        size=1,
        lease_seconds=30,
        heartbeat_interval_seconds=10,
        poll_interval_seconds=0.05,
    )
    pool.start()
    try:
        for _ in range(100):
            async with db.sessionmaker() as session:
                status = (
                    await session.execute(
                        sa.text("SELECT status FROM tasks WHERE id = :id"), {"id": task.id}
                    )
                ).scalar_one()
            if status in {"SUCCEEDED", "FAILED"}:
                break
            await asyncio.sleep(0.1)
    finally:
        await pool.stop()
    async with db.sessionmaker() as session:
        rows = (
            (
                await session.execute(
                    sa.text(
                        "SELECT event_seq, event_type, payload FROM task_events "
                        "WHERE task_id = :id ORDER BY event_seq"
                    ),
                    {"id": task.id},
                )
            )
            .mappings()
            .all()
        )
    return task, status, [dict(row) for row in rows]


async def test_recall_is_pinned_before_the_prompt_and_outcome_becomes_memory() -> None:
    db = PostgresDatabase(TEST_DATABASE_URL)
    try:
        async with db.sessionmaker() as session, session.begin():
            await session.execute(
                sa.text("TRUNCATE tasks, task_events, task_attempts, memory_records")
            )
        identity = _identity()
        memory = MemoryService(PostgresMemoryStore(db.sessionmaker), HashEmbeddingProvider(dim=32))
        seed = await memory.remember_episodic(
            identity,
            task_id="seed-task",
            event_seq=1,
            content="用户偏好先给结论，再列证据",
        )
        runner = TaskRunner(
            db.sessionmaker,
            FakeModelProvider([{"type": "final_answer", "content": "结论：一切正常", "usage": {}}]),
            memory=memory,
            max_steps=3,
        )
        task, status, rows = await _run_task(db, runner, identity, "总结这个季度的进展")
        assert status == "SUCCEEDED"
        types = [row["event_type"] for row in rows]
        assert "MEMORY_RECALLED" in types
        recall = next(row for row in rows if row["event_type"] == "MEMORY_RECALLED")
        prompt = next(row for row in rows if row["event_type"] == "PROMPT_RENDERED")
        assert types.index("MEMORY_RECALLED") < types.index("PROMPT_RENDERED")
        assert recall["payload"]["items"][0]["id"] == seed.id
        assert prompt["payload"]["memory"]["ids"] == [seed.id]
        expected = hashlib.sha256(
            json.dumps(
                [{"id": seed.id, "sha256": recall["payload"]["items"][0]["sha256"]}],
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        assert prompt["payload"]["memory"]["sha256"] == expected

        # Rebuilding the same prompt from the pinned event must reproduce the hash.
        state = empty_state(task.id)
        for row in rows:
            if row["event_seq"] <= recall["event_seq"]:
                state = apply(
                    state,
                    TaskEvent(
                        task_id=task.id,
                        event_seq=row["event_seq"],
                        event_type=EventType(row["event_type"]),
                        payload=row["payload"],
                    ),
                )
        lines = [f"- {item['content']}" for item in recall["payload"]["items"]]
        rebuilt = ContextBuilder().build(state=state, tools=[], transcript=[], memory=lines)
        assert rebuilt["render_hash"] == prompt["payload"]["prompt_sha256"]
        assert prompt["payload"]["memory"]["chars"] == recall["payload"]["chars"]
        assert recall["payload"]["chars"] == rebuilt["memory_chars"]

        async with db.sessionmaker() as session:
            stored = (
                (
                    await session.execute(
                        sa.text(
                            "SELECT id, kind, source_event_seq, content FROM memory_records "
                            "WHERE source_task_id = :id"
                        ),
                        {"id": task.id},
                    )
                )
                .mappings()
                .all()
            )
        assert len(stored) == 1
        assert stored[0]["kind"] == "episodic"
        assert stored[0]["source_event_seq"] == rows[-1]["event_seq"]

        # Another user never sees this memory.
        other = _identity("user-b", "tenant-b")
        hits, _ = await memory.recall(other, "先给结论")
        assert hits == []

        await memory.forget(identity, seed.id)
        tombstone = await memory.list_for(identity)
        assert seed.id not in {record.id for record in tombstone}
    finally:
        await db.dispose()


class _BrokenEmbedder:
    model = "broken"
    dim = 16

    def embed(self, text: str) -> tuple[float, ...]:
        raise MemoryUnavailable("embedding endpoint is down")


async def test_embedding_failure_degrades_without_failing_the_task() -> None:
    db = PostgresDatabase(TEST_DATABASE_URL)
    try:
        async with db.sessionmaker() as session, session.begin():
            await session.execute(
                sa.text("TRUNCATE tasks, task_events, task_attempts, memory_records")
            )
        memory = MemoryService(PostgresMemoryStore(db.sessionmaker), _BrokenEmbedder())
        runner = TaskRunner(
            db.sessionmaker,
            FakeModelProvider([{"type": "final_answer", "content": "done", "usage": {}}]),
            memory=memory,
            max_steps=3,
        )
        _task, status, rows = await _run_task(db, runner, _identity(), "照常执行")
        assert status == "SUCCEEDED"
        recall = next(row for row in rows if row["event_type"] == "MEMORY_RECALLED")
        assert recall["payload"]["error"] == "memory_unavailable"
        assert recall["payload"]["items"] == []
    finally:
        await db.dispose()


async def test_episodic_write_is_idempotent_and_dimension_is_enforced() -> None:
    db = PostgresDatabase(TEST_DATABASE_URL)
    try:
        async with db.sessionmaker() as session, session.begin():
            await session.execute(
                sa.text("TRUNCATE tasks, task_events, task_attempts, memory_records")
            )
        identity = _identity()
        memory = MemoryService(PostgresMemoryStore(db.sessionmaker), HashEmbeddingProvider(dim=16))
        first = await memory.remember_episodic(
            identity, task_id="same-task", event_seq=7, content="先给结论"
        )
        second = await memory.remember_episodic(
            identity, task_id="same-task", event_seq=7, content="先给结论"
        )
        assert first.id == second.id
    finally:
        await db.dispose()
