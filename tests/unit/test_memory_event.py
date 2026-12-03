from aegisloop.domain.enums import EventType
from aegisloop.domain.models import TaskEvent
from aegisloop.domain.reducer import apply, empty_state, state_hash


def test_memory_recall_is_bookkeeping_not_state() -> None:
    state = empty_state("memory-task")
    event = TaskEvent(
        task_id="memory-task",
        event_seq=1,
        event_type=EventType.MEMORY_RECALLED,
        payload={"items": [{"id": "m-1", "sha256": "abc", "content": "先给结论"}]},
    )
    after = apply(state, event)

    assert after.last_event_seq == 1
    assert after.status == state.status
    assert after.steps == state.steps
    assert after.model_calls == state.model_calls
    assert state_hash(after) == state_hash(state)
