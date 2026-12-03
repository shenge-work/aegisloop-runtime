"""The harness boundary: forgiving parsing, strict meaning, auditable assembly."""

import asyncio

from aegisloop.application.tool_executor import ToolExecutor
from aegisloop.domain.enums import EventType
from aegisloop.domain.models import TaskEvent
from aegisloop.domain.reducer import empty_state
from aegisloop.harness.context import (
    ContextBuilder,
    ToolBinding,
    TranscriptItem,
    transcript_from_events,
)
from aegisloop.harness.dispatcher import ToolDispatcher
from aegisloop.harness.planner import FINAL, INVALID, TOOL, Planner
from aegisloop.infrastructure.persistence.tool_calls import InMemoryToolInvocationStore
from aegisloop.infrastructure.tools import build_default_registry
from aegisloop.mcp.gateway import McpGateway
from aegisloop.security.identity import IdentityContext
from aegisloop.security.policy import DefaultPolicyEngine
from aegisloop.security.tool_access import ToolAccessController


def _identity(*scopes: str) -> IdentityContext:
    return IdentityContext(
        subject="tenant-a/user-a",
        tenant_id="tenant-a",
        user_id="user-a",
        scopes=frozenset(scopes),
        session_id=None,
        policy_version="test",
    )


def _dispatcher(registry=None) -> ToolDispatcher:
    registry = registry or build_default_registry()
    access = ToolAccessController(DefaultPolicyEngine())
    gateway = McpGateway(
        registry, access, ToolExecutor(InMemoryToolInvocationStore(), stale_after_seconds=60)
    )
    return ToolDispatcher(gateway, registry=registry, access=access)


def test_plain_text_is_a_final_answer() -> None:
    command = Planner().parse({"type": "final_answer", "content": "done"})
    assert command.kind == FINAL
    assert command.content == "done"


def test_tool_call_inside_a_code_fence_is_parsed() -> None:
    command = Planner().parse(
        {
            "type": "final_answer",
            "content": "```json\n"
            + '{"type":"tool_call","tool":"runtime.echo","arguments":{"text":"hi"}}\n'
            + "```",
        }
    )
    assert command.kind == TOOL
    assert command.tool == "runtime.echo"
    assert command.arguments == {"text": "hi"}


def test_tool_call_without_a_name_is_invalid_not_guessed() -> None:
    command = Planner().parse({"type": "tool_call", "arguments": {"text": "hi"}})
    assert command.kind == INVALID
    assert "tool name" in command.error


def test_non_object_arguments_are_invalid() -> None:
    command = Planner().parse({"type": "tool_call", "tool": "runtime.echo", "arguments": ["hi"]})
    assert command.kind == INVALID


def test_context_lists_only_the_bindings_it_is_given() -> None:
    request = ContextBuilder(max_chars=2_000).build(
        state=empty_state("task-1"),
        tools=[ToolBinding("runtime", "echo", "Echo text", {"type": "object"}, "1")],
        transcript=[],
    )
    assert request["tools"][0]["name"] == "runtime.echo"
    assert "runtime.echo" in request["messages"][0]["content"]
    assert "one JSON object per step" in request["messages"][0]["content"]
    assert request["step"] == 1


def test_context_drops_the_oldest_steps_and_says_how_many() -> None:
    transcript = [TranscriptItem(kind="model", text="x" * 400, seq=index) for index in range(6)]
    request = ContextBuilder(max_chars=1_200, keep_recent=2).build(
        state=empty_state("task-1"), tools=[], transcript=transcript
    )
    rendered = "\n".join(message["content"] for message in request["messages"])
    assert "earlier steps omitted" in rendered
    assert rendered.count("x" * 400) < 6


def test_transcript_is_rebuilt_from_committed_events_only() -> None:
    events = [
        TaskEvent(
            task_id="task-1",
            event_seq=1,
            event_type=EventType.MODEL_RESULT_COMMITTED,
            payload={"inline": {"type": "tool_call", "content": ""}},
        ),
        TaskEvent(
            task_id="task-1",
            event_seq=2,
            event_type=EventType.TOOL_RESULT_COMMITTED,
            payload={
                "inline": {"tool": "runtime.echo", "result": {"text": "hi"}},
                "tool": "runtime.echo",
            },
        ),
        TaskEvent(
            task_id="task-1",
            event_seq=3,
            event_type=EventType.MODEL_RESULT_COMMITTED,
            payload={"inline": {"type": "final_answer", "content": "done"}},
        ),
    ]
    transcript = transcript_from_events(events)
    assert [item.kind for item in transcript] == ["model", "tool", "model"]
    assert '"text": "hi"' in transcript[1].text
    assert transcript[1].name == "runtime.echo"
    assert transcript[2].text == "done"


def test_dispatcher_resolves_full_and_unique_short_names() -> None:
    dispatcher = _dispatcher()
    identity = _identity("tools:call")
    assert dispatcher.resolve_for(identity, "runtime.echo").name == "runtime.echo"
    assert dispatcher.resolve_for(identity, "echo").name == "runtime.echo"
    assert dispatcher.resolve_for(identity, "missing") is None


def test_dispatcher_hides_tools_the_caller_may_not_use() -> None:
    dispatcher = _dispatcher()
    identity = _identity()
    assert dispatcher.bindings_for(identity) == []
    assert dispatcher.resolve_for(identity, "runtime.echo") is None


def test_dispatcher_uses_a_stable_key_for_the_same_step() -> None:
    dispatcher = _dispatcher()

    async def run() -> list[str]:
        first = await dispatcher.dispatch(
            _identity("tools:call"),
            task_id="task-1",
            step_seq=1,
            name="runtime.echo",
            arguments={"text": "hi"},
        )
        second = await dispatcher.dispatch(
            _identity("tools:call"),
            task_id="task-1",
            step_seq=1,
            name="runtime.echo",
            arguments={"text": "hi"},
        )
        return [first.idempotency_key, second.idempotency_key]

    keys = asyncio.run(run())
    assert keys[0] == keys[1]


def test_context_shows_the_tool_argument_schema_not_only_the_name() -> None:
    request = ContextBuilder(max_chars=2_000).build(
        state=empty_state("task-1"),
        tools=[
            ToolBinding(
                "bench-sandbox",
                "read_record",
                "Read one business record",
                {
                    "type": "object",
                    "properties": {"id": {"type": "string"}},
                    "required": ["id"],
                    "additionalProperties": False,
                },
                "1",
            )
        ],
        transcript=[],
    )
    system = request["messages"][0]["content"]
    assert "bench-sandbox.read_record" in system
    assert '"required":["id"]' in system
    assert '"additionalProperties":false' in system
