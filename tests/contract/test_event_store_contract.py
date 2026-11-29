import pytest

from aegisloop.domain.enums import EventType
from aegisloop.domain.errors import Conflict
from aegisloop.infrastructure.persistence.in_memory import InMemoryEventStore


async def test_event_sequence_is_contiguous() -> None:
    store = InMemoryEventStore()
    first = await store.append("task-1", 0, EventType.TASK_CREATED, {})
    second = await store.append("task-1", 1, EventType.TASK_STARTED, {})
    assert (first.event_seq, second.event_seq) == (1, 2)
    assert await store.latest_seq("task-1") == 2


async def test_stale_expected_sequence_is_rejected() -> None:
    store = InMemoryEventStore()
    await store.append("task-1", 0, EventType.TASK_CREATED, {})
    with pytest.raises(Conflict):
        await store.append("task-1", 0, EventType.TASK_STARTED, {})


async def test_stream_after_returns_only_new_events() -> None:
    store = InMemoryEventStore()
    await store.append("task-1", 0, EventType.TASK_CREATED, {})
    await store.append("task-1", 1, EventType.TASK_STARTED, {})
    events = [event async for event in store.stream_after("task-1", 1)]
    assert [event.event_seq for event in events] == [2]
