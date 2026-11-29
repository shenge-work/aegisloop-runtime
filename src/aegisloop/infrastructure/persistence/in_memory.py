import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator
from copy import deepcopy
from typing import Any

from aegisloop.domain.enums import EventType
from aegisloop.domain.errors import Conflict
from aegisloop.domain.models import Task, TaskEvent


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


class InMemoryEventStore:
    def __init__(self) -> None:
        self._events: dict[str, list[TaskEvent]] = defaultdict(list)
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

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
                payload=deepcopy(payload),
                fencing_token=fencing_token,
            )
            events.append(event)
            return deepcopy(event)

    async def stream_after(self, task_id: str, seq: int = 0) -> AsyncIterator[TaskEvent]:
        snapshot = deepcopy(self._events[task_id])
        for event in snapshot:
            if event.event_seq > seq:
                yield event

    async def latest_seq(self, task_id: str) -> int:
        return len(self._events[task_id])
