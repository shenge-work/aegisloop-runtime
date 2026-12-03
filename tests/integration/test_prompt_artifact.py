"""Artifact prompt bodies read back byte-for-byte with the committed hash."""

import hashlib
import json
import os
import uuid

import pytest
import sqlalchemy as sa

from aegisloop.application.tasks import TaskService
from aegisloop.domain.enums import EventType
from aegisloop.domain.models import utc_now
from aegisloop.execution.runner import TaskRunner
from aegisloop.infrastructure.artifacts import InMemoryArtifactStore
from aegisloop.infrastructure.models.fake import FakeModelProvider
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase, PostgresEventStore
from aegisloop.security.identity import IdentityContext

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="AEGISLOOP_TEST_DATABASE_URL is not set"
)


@pytest.fixture
async def database():
    db = PostgresDatabase(TEST_DATABASE_URL)
    async with db.sessionmaker() as session, session.begin():
        await session.execute(
            sa.text("TRUNCATE tasks, task_events, task_attempts, outbox RESTART IDENTITY")
        )
    try:
        yield db
    finally:
        await db.dispose()


async def test_artifact_prompt_round_trips(database) -> None:
    identity = IdentityContext(
        subject="tenant-prompt-artifact/user-a",
        tenant_id="tenant-prompt-artifact",
        user_id="user-a",
        scopes=frozenset({"tasks:write"}),
        session_id=None,
        policy_version="test",
    )
    service = TaskService(unit_of_work=database.unit_of_work, attempts=database.attempt_queue)
    task = await service.create_task(
        identity,
        goal="artifact prompt",
        client_request_id=f"artifact-{uuid.uuid4().hex[:8]}",
        harness_version="h1-basic-v1",
        model_config={"provider": "fake"},
        budget={"max_tokens": 100},
    )
    attempt = await database.attempt_queue.claim_task(
        task.id, "worker-artifact", now=utc_now(), lease_seconds=30
    )
    assert attempt is not None

    artifacts = InMemoryArtifactStore()
    model = FakeModelProvider()
    runner = TaskRunner(
        database.sessionmaker,
        model,
        max_steps=2,
        artifacts=artifacts,
        prompt_render_mode="artifact",
    )
    await runner.handle(attempt)

    async with database.sessionmaker() as session:
        events = [event async for event in PostgresEventStore(session).stream_after(task.id, 0)]
    rendered = next(event for event in events if event.event_type is EventType.PROMPT_RENDERED)
    payload = rendered.payload
    body = await artifacts.get(payload["prompt_body"]["artifact_uri"])
    canonical = json.dumps(
        model.requests[0]["messages"],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    assert body == canonical
    assert hashlib.sha256(body).hexdigest() == payload["prompt_sha256"]
    assert payload["prompt_chars"] == sum(
        len(message["content"]) for message in model.requests[0]["messages"]
    )
    assert payload["tool_count"] == 0
    assert payload["model"] == "fakemodelprovider"
