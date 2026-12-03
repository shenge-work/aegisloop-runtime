"""Prompt rendering is deterministic and its omission count is single-sourced."""

from aegisloop.domain.enums import EventType
from aegisloop.domain.models import TaskEvent
from aegisloop.domain.reducer import TaskState, apply, empty_state, state_hash
from aegisloop.harness.context import ContextBuilder, TranscriptItem


def _state():
    return TaskState(task_id="task-prompt", goal="find the answer", harness_version="h1-basic-v1")


def test_same_state_renders_the_same_hash() -> None:
    state = _state()
    transcript = [
        TranscriptItem(kind="model", text=f"step-{index}", seq=index) for index in range(8)
    ]
    builder = ContextBuilder(max_chars=240, keep_recent=2)
    first = builder.build(state=state, tools=[], transcript=transcript)
    second = builder.build(state=state, tools=[], transcript=transcript)
    assert first["render_hash"] == second["render_hash"]
    assert first["messages"] == second["messages"]


def test_changing_one_message_changes_the_hash() -> None:
    state = _state()
    builder = ContextBuilder(max_chars=600, keep_recent=2)
    first = builder.build(
        state=state,
        tools=[],
        transcript=[TranscriptItem(kind="model", text="aaaa", seq=1)],
    )
    second = builder.build(
        state=state,
        tools=[],
        transcript=[TranscriptItem(kind="model", text="aaab", seq=1)],
    )
    assert first["render_hash"] != second["render_hash"]


def test_omitted_steps_matches_the_prompt_hint() -> None:
    state = _state()
    transcript = [TranscriptItem(kind="model", text="x" * 40, seq=index) for index in range(8)]
    builder = ContextBuilder(max_chars=200, keep_recent=2)
    request = builder.build(state=state, tools=[], transcript=transcript)
    omitted = request["omitted_steps"]
    assert omitted > 0
    assert any(
        f"[{omitted} earlier steps omitted" in message["content"] for message in request["messages"]
    )


def test_prompt_event_does_not_change_semantic_state_hash() -> None:
    state = apply(
        empty_state("task-prompt"),
        TaskEvent(
            task_id="task-prompt",
            event_seq=1,
            event_type=EventType.TASK_CREATED,
            payload={"goal": "g", "harness_version": "h1-basic-v1"},
        ),
    )
    before = state_hash(state)
    rendered = apply(
        state,
        TaskEvent(
            task_id="task-prompt",
            event_seq=2,
            event_type=EventType.PROMPT_RENDERED,
            payload={"prompt_sha256": "a" * 64, "prompt_body": {"mode": "hash"}},
        ),
    )
    assert rendered.last_event_seq == 2
    assert rendered.model_calls == state.model_calls
    assert state_hash(rendered) == before
