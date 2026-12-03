import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator
from copy import deepcopy
from datetime import datetime, timedelta
from typing import Any

from aegisloop.domain.enums import AttemptStatus, EventType
from aegisloop.domain.errors import Conflict, StaleFencingToken
from aegisloop.domain.models import Attempt, Task, TaskEvent, utc_now
from aegisloop.domain.redaction import sanitize_event_payload


class InMemoryTaskRepository:
    """Development adapter; production must make task + event writes transactional."""

    def __init__(self) -> None:
        self._tasks: dict[str, Task] = {}
        self._request_index: dict[tuple[str, str, str], str] = {}
        self._lock = asyncio.Lock()

    async def add(self, task: Task, client_request_id: str) -> None:
        key = (task.tenant_id, task.user_id, client_request_id)
        async with self._lock:
            if key in self._request_index or task.id in self._tasks:
                raise Conflict("Task or client_request_id already exists")
            self._tasks[task.id] = deepcopy(task)
            self._request_index[key] = task.id

    async def get(self, task_id: str) -> Task | None:
        task = self._tasks.get(task_id)
        return deepcopy(task) if task is not None else None

    async def get_by_client_request_id(
        self, tenant_id: str, user_id: str, client_request_id: str
    ) -> Task | None:
        task_id = self._request_index.get((tenant_id, user_id, client_request_id))
        return await self.get(task_id) if task_id is not None else None

    async def save(self, task: Task, expected_version: int) -> Task:
        async with self._lock:
            current = self._tasks.get(task.id)
            if current is None or current.version != expected_version:
                raise Conflict("Task was modified concurrently")
            saved = deepcopy(task)
            saved.version = expected_version + 1
            self._tasks[task.id] = saved
            return deepcopy(saved)

    async def count_active(self) -> int:
        active = {"PENDING", "RUNNING", "WAITING_APPROVAL", "CANCELING"}
        return sum(1 for task in self._tasks.values() if task.status.value in active)

    async def count_for_tenant(self, tenant_id: str, *, day_start: datetime) -> tuple[int, int]:
        """(open tasks, tasks created today). Used by the dev quota counter only."""

        open_states = {"PENDING", "RUNNING", "WAITING_APPROVAL", "CANCELING"}
        rows = [task for task in self._tasks.values() if task.tenant_id == tenant_id]
        concurrent = sum(1 for task in rows if task.status.value in open_states)
        today = sum(1 for task in rows if task.created_at >= day_start)
        return concurrent, today


class InMemoryEventStore:
    def __init__(self, max_payload_bytes: int | None = None, signal: object | None = None) -> None:
        self._events: dict[str, list[TaskEvent]] = defaultdict(list)
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._max_payload_bytes = max_payload_bytes
        self._signal = signal

    async def append(
        self,
        task_id: str,
        expected_seq: int,
        event_type: EventType,
        payload: dict[str, Any],
        fencing_token: int = 0,
    ) -> TaskEvent:
        async with self._locks[task_id]:
            events = self._events[task_id]
            if expected_seq != len(events):
                raise Conflict(f"Expected event_seq {expected_seq}, actual {len(events)}")
            event = TaskEvent(
                task_id=task_id,
                event_seq=expected_seq + 1,
                event_type=event_type,
                payload=sanitize_event_payload(payload, max_bytes=self._max_payload_bytes),
                fencing_token=fencing_token,
            )
            events.append(event)
            if self._signal is not None:
                self._signal.publish(task_id)  # type: ignore[attr-defined]
            return deepcopy(event)

    async def stream_after(self, task_id: str, seq: int = 0) -> AsyncIterator[TaskEvent]:
        snapshot = deepcopy(self._events[task_id])
        for event in snapshot:
            if event.event_seq > seq:
                yield event

    async def latest_seq(self, task_id: str) -> int:
        return len(self._events[task_id])


class InMemoryAttemptQueue:
    """Development adapter mirroring the PostgreSQL lease semantics."""

    _CLAIMABLE = {AttemptStatus.QUEUED, AttemptStatus.RETRY_SCHEDULED}

    def __init__(self) -> None:
        self._attempts: dict[str, Attempt] = {}
        self._lock = asyncio.Lock()

    async def enqueue(
        self, task_id: str, available_at: datetime | None = None, priority: int = 0
    ) -> Attempt:
        open_statuses = {
            AttemptStatus.QUEUED,
            AttemptStatus.LEASED,
            AttemptStatus.RUNNING,
            AttemptStatus.RETRY_SCHEDULED,
        }
        async with self._lock:
            if any(
                item.task_id == task_id and item.status in open_statuses
                for item in self._attempts.values()
            ):
                raise Conflict(f"task {task_id} already has an open attempt")
            attempt = Attempt(
                task_id=task_id, available_at=available_at or utc_now(), priority=priority
            )
            self._attempts[attempt.id] = attempt
            return deepcopy(attempt)

    async def claim(self, worker_id: str, *, now: datetime, lease_seconds: int) -> Attempt | None:
        async with self._lock:
            candidates = [
                attempt
                for attempt in self._attempts.values()
                if attempt.status in self._CLAIMABLE
                and attempt.available_at <= now
                and (attempt.lease_expires_at is None or attempt.lease_expires_at <= now)
            ]
            if not candidates:
                return None
            attempt = min(
                candidates,
                key=lambda item: (-item.priority, item.available_at, item.created_at),
            )
            attempt.fencing_token = (
                max(
                    (
                        other.fencing_token
                        for other in self._attempts.values()
                        if other.task_id == attempt.task_id
                    ),
                    default=0,
                )
                + 1
            )
            attempt.status = AttemptStatus.LEASED
            attempt.lease_owner = worker_id
            attempt.lease_expires_at = now + timedelta(seconds=lease_seconds)
            return deepcopy(attempt)

    async def mark_running(
        self, attempt_id: str, worker_id: str, fencing_token: int, *, now: datetime
    ) -> bool:
        async with self._lock:
            attempt = self._attempts.get(attempt_id)
            if not _holds_lease(attempt, worker_id, fencing_token, now):
                return False
            assert attempt is not None
            attempt.status = AttemptStatus.RUNNING
            return True

    async def heartbeat(
        self,
        attempt_id: str,
        worker_id: str,
        fencing_token: int,
        *,
        now: datetime,
        lease_seconds: int,
    ) -> bool:
        async with self._lock:
            attempt = self._attempts.get(attempt_id)
            if not _holds_lease(attempt, worker_id, fencing_token, now):
                return False
            assert attempt is not None and attempt.lease_expires_at is not None
            attempt.lease_expires_at = now + timedelta(seconds=lease_seconds)
            return True

    async def complete(self, attempt_id: str, worker_id: str, fencing_token: int) -> bool:
        async with self._lock:
            attempt = self._attempts.get(attempt_id)
            if (
                attempt is None
                or attempt.lease_owner != worker_id
                or attempt.fencing_token != fencing_token
                or attempt.status not in {AttemptStatus.LEASED, AttemptStatus.RUNNING}
            ):
                return False
            attempt.status = AttemptStatus.COMPLETED
            return True

    async def reap(self, *, now: datetime) -> int:
        async with self._lock:
            reclaimed = 0
            for attempt in self._attempts.values():
                if (
                    attempt.status in {AttemptStatus.LEASED, AttemptStatus.RUNNING}
                    and attempt.lease_expires_at is not None
                    and attempt.lease_expires_at < now
                ):
                    attempt.status = AttemptStatus.RETRY_SCHEDULED
                    attempt.lease_owner = None
                    attempt.lease_expires_at = None
                    attempt.available_at = now
                    attempt.retry_count += 1
                    reclaimed += 1
            return reclaimed

    async def open_count(self, task_id: str) -> int:
        async with self._lock:
            return sum(
                1
                for attempt in self._attempts.values()
                if attempt.task_id == task_id
                and attempt.status
                in {
                    AttemptStatus.QUEUED,
                    AttemptStatus.RETRY_SCHEDULED,
                    AttemptStatus.LEASED,
                    AttemptStatus.RUNNING,
                }
            )

    async def cancel_for_task(self, task_id: str) -> int:
        async with self._lock:
            canceled = 0
            for attempt in self._attempts.values():
                if attempt.task_id == task_id and attempt.status in {
                    AttemptStatus.QUEUED,
                    AttemptStatus.RETRY_SCHEDULED,
                    AttemptStatus.LEASED,
                    AttemptStatus.RUNNING,
                }:
                    attempt.status = AttemptStatus.CANCELED
                    attempt.lease_owner = None
                    attempt.lease_expires_at = None
                    canceled += 1
            return canceled

    async def verify(
        self, attempt_id: str, worker_id: str, fencing_token: int, *, now: datetime
    ) -> None:
        attempt = self._attempts.get(attempt_id)
        if not _holds_lease(attempt, worker_id, fencing_token, now):
            raise StaleFencingToken("Lease owner, fencing token or expiry check failed")


def _holds_lease(
    attempt: Attempt | None, worker_id: str, fencing_token: int, now: datetime
) -> bool:
    return (
        attempt is not None
        and attempt.status in {AttemptStatus.LEASED, AttemptStatus.RUNNING}
        and attempt.lease_owner == worker_id
        and attempt.fencing_token == fencing_token
        and attempt.lease_expires_at is not None
        and now < attempt.lease_expires_at
    )
