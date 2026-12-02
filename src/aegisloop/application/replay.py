"""Event replay with checkpoint acceleration.

Replay is the only way an attempt learns what already happened. A checkpoint is a
cache: it must hash-verify, otherwise the replay falls back to event 0.
"""

import json
from dataclasses import dataclass

from aegisloop.application.ports import CheckpointStore, EventStore
from aegisloop.domain.models import CheckpointRecord
from aegisloop.domain.reducer import TaskState, apply, empty_state, state_hash


@dataclass(frozen=True, slots=True)
class ReplayResult:
    state: TaskState
    used_checkpoint: bool
    discarded_checkpoint: bool


async def rebuild_state(
    events: EventStore,
    checkpoints: CheckpointStore,
    task_id: str,
    harness_version: str,
) -> ReplayResult:
    record = await checkpoints.load(task_id)
    state = empty_state(task_id)
    used = False
    discarded = False

    if record is not None:
        candidate = _verified(record, harness_version)
        if candidate is None:
            discarded = True
        else:
            state = candidate
            used = True

    async for event in events.stream_after(task_id, state.last_event_seq):
        state = apply(state, event)

    return ReplayResult(state=state, used_checkpoint=used, discarded_checkpoint=discarded)


async def save_checkpoint(checkpoints: CheckpointStore, state: TaskState) -> CheckpointRecord:
    record = CheckpointRecord(
        task_id=state.task_id,
        last_event_seq=state.last_event_seq,
        state_json=state.to_dict(),
        state_hash=state_hash(state),
        harness_version=state.harness_version,
    )
    await checkpoints.save(record)
    return record


def _verified(record: CheckpointRecord, harness_version: str) -> TaskState | None:
    if record.harness_version != harness_version:
        return None
    try:
        candidate = TaskState.from_dict(json.loads(json.dumps(record.state_json)))
    except (KeyError, TypeError, ValueError):
        return None
    if candidate.task_id != record.task_id:
        return None
    if candidate.last_event_seq != record.last_event_seq:
        return None
    if state_hash(candidate) != record.state_hash:
        return None
    return candidate
