"""SSE framing and resume semantics are independent of the HTTP transport."""

from types import SimpleNamespace

from aegisloop.api.routes.tasks import _event_stream, _resolve_cursor, _sse_frame
from aegisloop.domain.enums import EventType, TaskStatus
from aegisloop.domain.models import TaskEvent


def test_last_event_id_wins_over_after() -> None:
    assert _resolve_cursor(3, "7") == 7
    assert _resolve_cursor(9, "7") == 9
    assert _resolve_cursor(3, "not-a-number") == 3
    assert _resolve_cursor(3, None) == 3


def test_frame_has_id_event_and_json_data() -> None:
    event = TaskEvent(
        task_id="task-1",
        event_seq=4,
        event_type=EventType.TASK_SUCCEEDED,
        payload={"model_calls": 2},
    )
    frame = _sse_frame(event)
    assert frame.startswith("id: 4\nevent: TASK_SUCCEEDED\ndata: ")
    assert frame.endswith("\n\n")
    assert '"event_seq":4' in frame


async def test_stream_replays_after_cursor_then_closes_on_terminal() -> None:
    events = [
        TaskEvent(task_id="task-1", event_seq=1, event_type=EventType.TASK_CREATED, payload={}),
        TaskEvent(task_id="task-1", event_seq=2, event_type=EventType.TASK_STARTED, payload={}),
    ]

    class Service:
        async def list_events(self, identity, task_id, after=0):
            return [event for event in events if event.event_seq > after]

        async def get_task(self, identity, task_id):
            return SimpleNamespace(status=TaskStatus.SUCCEEDED)

    class Request:
        async def is_disconnected(self):
            return False

    frames = [frame async for frame in _event_stream(Request(), Service(), None, "task-1", 1)]
    assert frames[0] == "retry: 1000\n\n"
    assert [line.splitlines()[0] for line in frames[1:]] == ["id: 2"]


async def test_event_store_publishes_and_listener_wakes() -> None:
    from aegisloop.infrastructure.persistence.in_memory import InMemoryEventStore
    from aegisloop.infrastructure.streaming import MemoryEventListener

    listener = MemoryEventListener()
    store = InMemoryEventStore(signal=listener)
    subscription = listener.subscribe("task-1")
    await store.append("task-1", 0, EventType.TASK_CREATED, {})

    assert await subscription.wait(0.01) is True
    subscription.close()
    assert await listener.wait("task-1", 0.01) is False


async def test_two_watchers_both_wake_without_clearing_each_other() -> None:
    from aegisloop.infrastructure.streaming import MemoryEventListener

    listener = MemoryEventListener()
    first = listener.subscribe("task-1")
    second = listener.subscribe("task-1")
    listener.publish("task-1")

    assert await first.wait(0.01) is True
    assert await second.wait(0.01) is True
    assert await first.wait(0.01) is False
    first.close()
    second.close()
