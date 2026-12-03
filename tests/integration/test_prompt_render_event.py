"""Every model call is preceded by one PROMPT_RENDERED event, and it is not progress."""

import os

import pytest
import sqlalchemy as sa

from aegisloop.application.tasks import TaskService
from aegisloop.domain.enums import EventType
from aegisloop.domain.models import utc_now
from aegisloop.domain.reducer import apply, empty_state, state_hash
from aegisloop.execution.runner import TaskRunner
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


async def _create(database):
    identity = IdentityContext(
        subject="tenant-prompt/user-a",
        tenant_id="tenant-prompt",
        user_id="user-a",
        scopes=frozenset({"tasks:write"}),
        session_id=None,
        policy_version="test",
    )
    service = TaskService(unit_of_work=database.unit_of_work, attempts=database.attempt_queue)
    return await service.create_task(
        identity,
        goal="prompt render",
        client_request_id="prompt-render-1",
        harness_version="h1-basic-v1",
        model_config={"provider": "fake"},
        budget={"max_tokens": 100},
    )


async def test_prompt_render_precedes_model_result_and_does_not_move_state(database) -> None:
    task = await _create(database)
    attempt = await database.attempt_queue.claim_task(
        task.id, "worker-prompt", now=utc_now(), lease_seconds=30
    )
    assert attempt is not None

    runner = TaskRunner(
        database.sessionmaker,
        FakeModelProvider(),
        max_steps=2,
        registered_harness_versions=["h1-basic-v1"],
        prompt_render_mode="hash",
    )
    await runner.handle(attempt)

    async with database.sessionmaker() as session:
        events = [event async for event in PostgresEventStore(session).stream_after(task.id, 0)]

    assert [event.event_type for event in events] == [
        EventType.TASK_CREATED,
        EventType.TASK_STARTED,
        EventType.PROMPT_RENDERED,
        EventType.MODEL_RESULT_COMMITTED,
        EventType.TASK_SUCCEEDED,
    ]
    render = events[2].payload
    assert len(render["prompt_sha256"]) == 64
    assert render["prompt_body"] == {"mode": "hash"}
    assert render["harness_version"] == "h1-basic-v1"
    assert render["tool_count"] == 0
    assert len(render["tools_fingerprint"]) == 64
    assert render["step_seq"] == 1

    state = empty_state(task.id)
    for event in events:
        before = state_hash(state)
        state = apply(state, event)
        if event.event_type is EventType.PROMPT_RENDERED:
            assert state_hash(state) == before
    assert state.model_calls == 1
