"""Fenced commits: no worker may write unless it still holds the lease."""

from datetime import datetime
from typing import Any

from aegisloop.application.ports import AttemptStore, EventStore, TaskProjector
from aegisloop.domain.enums import EventType
from aegisloop.domain.errors import StaleFencingToken
from aegisloop.domain.models import Attempt, TaskEvent, utc_now


class FencedEventStore:
    """Wraps an EventStore so every append re-verifies attempt ownership first."""

    def __init__(self, events: EventStore, attempts: AttemptStore) -> None:
        self._events = events
        self._attempts = attempts

    async def append(
        self,
        attempt: Attempt,
        event_type: EventType,
        payload: dict[str, Any],
        *,
        expected_seq: int | None = None,
        now: datetime | None = None,
        projector: TaskProjector | None = None,
    ) -> TaskEvent:
        if attempt.lease_owner is None:
            raise StaleFencingToken("Attempt has no lease owner")

        moment = now or utc_now()
        await self._attempts.verify(
            attempt.id, attempt.lease_owner, attempt.fencing_token, now=moment
        )
        seq = expected_seq
        if seq is None:
            seq = await self._events.latest_seq(attempt.task_id)
        event = await self._events.append(
            attempt.task_id,
            seq,
            event_type,
            payload,
            fencing_token=attempt.fencing_token,
        )
        if projector is not None:
            await projector.project(attempt.task_id, event_type, payload, now=moment)
        return event
