"""Skill selection is committed before the first model call and replayed once."""

import os

import pytest
import sqlalchemy as sa

from aegisloop.application.tasks import TaskService
from aegisloop.domain.enums import EventType
from aegisloop.domain.models import utc_now
from aegisloop.execution.runner import TaskRunner
from aegisloop.infrastructure.models.fake import FakeModelProvider
from aegisloop.infrastructure.persistence.postgres import PostgresDatabase, PostgresEventStore
from aegisloop.security.identity import IdentityContext
from aegisloop.skills.loader import InMemorySkillPublisher, SkillSelector
from aegisloop.skills.manifest import SkillManifest

TEST_DATABASE_URL = os.environ.get("AEGISLOOP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="AEGISLOOP_TEST_DATABASE_URL is not set"
)

IDENTITY = IdentityContext(
    subject="tenant-skill/user-a",
    tenant_id="tenant-skill",
    user_id="user-a",
    scopes=frozenset({"tasks:write"}),
    session_id=None,
    policy_version="test",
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


def _manifest() -> SkillManifest:
    return SkillManifest(
        id="summarize",
        version="1.0.0",
        description="summarize long documents",
        entrypoint="skills/summarize.md",
        checksum="sha256:" + "a" * 64,
    )


async def _task(database, goal: str):
    service = TaskService(unit_of_work=database.unit_of_work, attempts=database.attempt_queue)
    return await service.create_task(
        IDENTITY,
        goal=goal,
        client_request_id=f"skill-{goal[:4]}",
        harness_version="h1-basic-v1",
        model_config={"provider": "fake"},
        budget={"max_tokens": 100},
    )


async def test_selection_event_precedes_the_model_and_reuses_on_replay(database) -> None:
    task = await _task(database, "summarize this paper")
    attempt = await database.attempt_queue.claim_task(
        task.id, "worker-skill", now=utc_now(), lease_seconds=30
    )
    assert attempt is not None

    model = FakeModelProvider()
    runner = TaskRunner(
        database.sessionmaker,
        model,
        max_steps=2,
        skill_selector=SkillSelector(),
        skill_manifests=[_manifest()],
    )
    await runner.handle(attempt)
    await runner.handle(attempt)

    async with database.sessionmaker() as session:
        events = [event async for event in PostgresEventStore(session).stream_after(task.id, 0)]
    selected = [event for event in events if event.event_type is EventType.SKILL_SELECTED]

    assert len(selected) == 1
    payload = selected[0].payload
    assert payload["skill_id"] == "summarize"
    assert payload["version"] == "1.0.0"
    assert payload["ranker"] == "bm25"
    assert payload["reason"].startswith("bm25:")
    assert payload["score"] > 0
    selected_index = events.index(selected[0])
    model_index = next(
        index
        for index, event in enumerate(events)
        if event.event_type is EventType.MODEL_RESULT_COMMITTED
    )
    assert selected_index < model_index
    assert any("[skills]" in message["content"] for message in model.requests[0]["messages"])


async def test_no_match_writes_no_event_and_tells_the_model(database) -> None:
    task = await _task(database, "deploy a cluster")
    attempt = await database.attempt_queue.claim_task(
        task.id, "worker-skill", now=utc_now(), lease_seconds=30
    )
    assert attempt is not None

    model = FakeModelProvider()
    runner = TaskRunner(
        database.sessionmaker,
        model,
        max_steps=2,
        skill_selector=SkillSelector(),
        skill_manifests=[_manifest()],
    )
    await runner.handle(attempt)

    async with database.sessionmaker() as session:
        events = [event async for event in PostgresEventStore(session).stream_after(task.id, 0)]
    assert not [event for event in events if event.event_type is EventType.SKILL_SELECTED]
    assert any(
        "[skills] 本回合无匹配 skill" in message["content"]
        for message in model.requests[0]["messages"]
    )


async def test_selected_body_is_loaded_through_skill_loader(database) -> None:
    body = "Summarize with three bullets.\n"
    publisher = InMemorySkillPublisher()
    checksum = publisher.publish("summarize", "1.0.0", body)
    manifest = SkillManifest(
        id="summarize",
        version="1.0.0",
        description="summarize long documents",
        entrypoint="skills/summarize.md",
        checksum=checksum,
    )
    task = await _task(database, "summarize this paper")
    attempt = await database.attempt_queue.claim_task(
        task.id, "worker-skill", now=utc_now(), lease_seconds=30
    )
    assert attempt is not None

    model = FakeModelProvider()
    runner = TaskRunner(
        database.sessionmaker,
        model,
        max_steps=2,
        skill_selector=SkillSelector(),
        skill_manifests=[manifest],
        skill_publisher=publisher,
    )
    await runner.handle(attempt)

    messages = [message["content"] for message in model.requests[0]["messages"]]
    assert any(
        content.startswith("[skill summarize@1.0.0]") and body.strip() in content
        for content in messages
    )
