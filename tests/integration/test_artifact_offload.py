"""Large model output must leave the event log and land in the artifact store."""

import json

from aegisloop.domain.enums import EventType
from aegisloop.domain.models import utc_now
from aegisloop.domain.reducer import apply, empty_state, state_hash
from aegisloop.execution.fenced import FencedEventStore
from aegisloop.execution.loop import AgentLoop
from aegisloop.infrastructure.artifacts import LocalArtifactStore
from aegisloop.infrastructure.models.fake import FakeModelProvider
from aegisloop.infrastructure.persistence.checkpoints import InMemoryCheckpointStore
from aegisloop.infrastructure.persistence.in_memory import (
    InMemoryAttemptQueue,
    InMemoryEventStore,
)


async def _setup(tmp_path):
    events = InMemoryEventStore()
    queue = InMemoryAttemptQueue()
    artifacts = LocalArtifactStore(tmp_path / "artifacts")
    await events.append(
        "task-artifact",
        0,
        EventType.TASK_CREATED,
        {"goal": "big output probe", "harness_version": "h1-basic-v1"},
    )
    state = apply(empty_state("task-artifact"), await _only_event(events))
    return events, queue, artifacts, state


async def _only_event(events: InMemoryEventStore):
    return [event async for event in events.stream_after("task-artifact", 0)][0]


async def test_large_output_goes_to_artifact_store(tmp_path) -> None:
    events, queue, artifacts, state = await _setup(tmp_path)
    body = "x" * (1024 * 1024)
    model = FakeModelProvider([{"type": "final_answer", "content": body}])

    await queue.enqueue("task-artifact")
    attempt = await queue.claim("worker-a", now=utc_now(), lease_seconds=30)
    assert attempt is not None

    loop = AgentLoop(FencedEventStore(events, queue), model, artifacts)
    new_state = await loop.step(attempt, state, now=utc_now())

    committed = [event async for event in events.stream_after("task-artifact", 1)][0]
    payload = committed.payload
    assert "inline" not in payload
    assert payload["artifact_uri"].startswith("local://")
    assert payload["size"] >= 1024 * 1024
    assert len(json.dumps(payload)) < 1024, "event payload must not carry the body"
    assert body not in json.dumps(payload)

    blob = await artifacts.get(payload["artifact_uri"])
    assert len(blob) == payload["size"]
    assert new_state.model_calls == 1
    assert new_state.artifact_refs == (payload["artifact_uri"],)


async def test_small_output_stays_inline(tmp_path) -> None:
    events, queue, artifacts, state = await _setup(tmp_path)
    model = FakeModelProvider([{"type": "plan", "steps": ["read", "summarize"]}])

    await queue.enqueue("task-artifact")
    attempt = await queue.claim("worker-a", now=utc_now(), lease_seconds=30)
    assert attempt is not None

    loop = AgentLoop(FencedEventStore(events, queue), model, artifacts)
    await loop.step(attempt, state, now=utc_now())

    committed = [event async for event in events.stream_after("task-artifact", 1)][0]
    assert committed.payload["inline"]["type"] == "plan"
    assert "artifact_uri" not in committed.payload


async def test_replay_after_two_steps_is_stable(tmp_path) -> None:
    events, queue, artifacts, state = await _setup(tmp_path)
    model = FakeModelProvider(
        [
            {"type": "plan", "steps": ["one"]},
            {"type": "final_answer", "content": "done"},
        ]
    )

    await queue.enqueue("task-artifact")
    attempt = await queue.claim("worker-a", now=utc_now(), lease_seconds=60)
    assert attempt is not None

    loop = AgentLoop(FencedEventStore(events, queue), model, artifacts)
    state = await loop.step(attempt, state, now=utc_now())
    state = await loop.step(attempt, state, now=utc_now())

    replay = empty_state("task-artifact")
    async for event in events.stream_after("task-artifact", 0):
        replay = apply(replay, event)

    assert state_hash(replay) == state_hash(state)
    assert replay.model_calls == 2


async def test_checkpoint_is_written_every_n_steps(tmp_path) -> None:
    events, queue, artifacts, state = await _setup(tmp_path)
    checkpoints = InMemoryCheckpointStore()
    model = FakeModelProvider(
        [
            {"type": "plan", "step": 1},
            {"type": "plan", "step": 2},
            {"type": "final_answer", "content": "done"},
        ]
    )

    await queue.enqueue("task-artifact")
    attempt = await queue.claim("worker-a", now=utc_now(), lease_seconds=60)
    assert attempt is not None

    loop = AgentLoop(
        FencedEventStore(events, queue),
        model,
        artifacts,
        checkpoints=checkpoints,
        checkpoint_every=2,
    )
    first = await loop.step(attempt, state, now=utc_now())
    second = await loop.step(attempt, first, now=utc_now())
    await loop.step(attempt, second, now=utc_now())

    record = await checkpoints.load("task-artifact")
    assert record is not None
    assert record.last_event_seq == 3, "checkpoint after the second model call only"
    assert record.state_hash == state_hash(second)
