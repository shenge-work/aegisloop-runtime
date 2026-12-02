from collections.abc import AsyncIterator
from typing import Any, Protocol

from aegisloop.domain.enums import EventType
from aegisloop.domain.models import Task, TaskEvent
from aegisloop.security.identity import IdentityContext


class TaskRepository(Protocol):
    async def add(self, task: Task, client_request_id: str) -> None: ...

    async def get(self, task_id: str) -> Task | None: ...

    async def get_by_client_request_id(
        self, tenant_id: str, user_id: str, client_request_id: str
    ) -> Task | None: ...

    async def save(self, task: Task, expected_version: int) -> Task: ...


class EventStore(Protocol):
    async def append(
        self,
        task_id: str,
        expected_seq: int,
        event_type: EventType,
        payload: dict[str, Any],
        fencing_token: int = 0,
    ) -> TaskEvent: ...

    async def stream_after(self, task_id: str, seq: int = 0) -> AsyncIterator[TaskEvent]: ...

    async def latest_seq(self, task_id: str) -> int: ...


class UnitOfWork(Protocol):
    """One transactional boundary. Task state, events and Outbox commit together."""

    tasks: "TaskRepository"
    events: "EventStore"

    async def __aenter__(self) -> "UnitOfWork": ...

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> bool: ...


class ModelProvider(Protocol):
    async def invoke(self, request: dict[str, Any]) -> dict[str, Any]: ...


class ToolGateway(Protocol):
    async def invoke(
        self,
        call: dict[str, Any],
        identity: IdentityContext,
        idempotency_key: str,
    ) -> dict[str, Any]: ...


class MemoryStore(Protocol):
    async def write(self, record: dict[str, Any], identity: IdentityContext) -> dict[str, Any]: ...

    async def recall(
        self, query: dict[str, Any], identity: IdentityContext
    ) -> list[dict[str, Any]]: ...


class PolicyEngine(Protocol):
    def authorize(
        self, identity: IdentityContext, action: str, resource: dict[str, Any]
    ) -> bool: ...
