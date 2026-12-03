from collections.abc import AsyncIterator
from datetime import date, datetime
from typing import Any, Protocol

from aegisloop.domain.approval import Approval
from aegisloop.domain.audit import AuditChainVerification, AuditEntry
from aegisloop.domain.enums import EventType
from aegisloop.domain.metering import UsageSummary
from aegisloop.domain.models import (
    ArtifactRef,
    Attempt,
    CheckpointRecord,
    OutboxMessage,
    Task,
    TaskEvent,
)
from aegisloop.domain.tenancy import QuotaCounts, Tenant, TenantQuota
from aegisloop.domain.tool import ToolInvocation
from aegisloop.memory.store import MemoryQuery, MemoryRecord
from aegisloop.security.identity import IdentityContext


class TaskRepository(Protocol):
    async def add(self, task: Task, client_request_id: str) -> None: ...

    async def get(self, task_id: str) -> Task | None: ...

    async def get_by_client_request_id(
        self, tenant_id: str, user_id: str, client_request_id: str
    ) -> Task | None: ...

    async def save(self, task: Task, expected_version: int) -> Task: ...

    async def count_active(self) -> int: ...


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
    attempts: "AttemptStore"
    outbox: "OutboxStore"

    async def __aenter__(self) -> "UnitOfWork": ...

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> bool: ...


class TaskProjector(Protocol):
    """Projects the task read model from a committed event, inside the same transaction."""

    async def project(
        self,
        task_id: str,
        event_type: EventType,
        payload: dict[str, Any],
        *,
        now: datetime,
    ) -> None: ...


class AttemptStore(Protocol):
    """Lease queue. Claiming, renewing, reclaiming and verifying attempt ownership."""

    async def enqueue(self, task_id: str, available_at: datetime | None = None) -> Attempt: ...

    async def claim(
        self, worker_id: str, *, now: datetime, lease_seconds: int
    ) -> Attempt | None: ...

    async def mark_running(
        self, attempt_id: str, worker_id: str, fencing_token: int, *, now: datetime
    ) -> bool: ...

    async def heartbeat(
        self,
        attempt_id: str,
        worker_id: str,
        fencing_token: int,
        *,
        now: datetime,
        lease_seconds: int,
    ) -> bool: ...

    async def complete(self, attempt_id: str, worker_id: str, fencing_token: int) -> bool: ...

    async def reap(self, *, now: datetime) -> int: ...

    async def open_count(self, task_id: str) -> int: ...

    async def cancel_for_task(self, task_id: str) -> int: ...

    async def verify(
        self, attempt_id: str, worker_id: str, fencing_token: int, *, now: datetime
    ) -> None: ...


class CheckpointStore(Protocol):
    async def load(self, task_id: str) -> CheckpointRecord | None: ...

    async def save(self, record: CheckpointRecord) -> None: ...


class ArtifactStore(Protocol):
    async def put(self, data: bytes, media_type: str) -> ArtifactRef: ...

    async def get(self, uri: str) -> bytes: ...


class ModelProvider(Protocol):
    async def invoke(self, request: dict[str, Any]) -> dict[str, Any]: ...


class ToolGateway(Protocol):
    async def invoke(
        self,
        call: dict[str, Any],
        identity: IdentityContext,
        idempotency_key: str,
    ) -> dict[str, Any]: ...


class ToolInvocationStore(Protocol):
    """Durable record of a tool call, keyed by the caller-supplied idempotency key.

    `begin` returns the record plus whether this caller owns the execution. Only the
    owner may call the external tool; everyone else either reads the cached result or
    learns that a call is in flight.
    """

    async def begin(
        self, key: str, request_hash: str, *, now: datetime, stale_after_seconds: int
    ) -> tuple[ToolInvocation, bool]: ...

    async def succeed(self, key: str, result: dict[str, Any], *, now: datetime) -> None: ...

    async def fail(self, key: str, error: dict[str, Any], *, now: datetime) -> None: ...

    async def mark_unknown(self, key: str, reason: dict[str, Any], *, now: datetime) -> None: ...

    async def get(self, key: str) -> ToolInvocation | None: ...


class OutboxStore(Protocol):
    async def enqueue(self, topic: str, payload: dict[str, Any], *, now: datetime) -> str: ...

    async def pending(self, *, limit: int) -> list[OutboxMessage]: ...

    async def record_attempt(self, message_id: str, *, now: datetime) -> int: ...

    async def confirm(self, message_id: str, *, now: datetime) -> None: ...


class ApprovalStore(Protocol):
    async def add(self, approval: Approval) -> None: ...

    async def get(self, approval_id: str) -> Approval | None: ...

    async def save(self, approval: Approval) -> None: ...


class AuditStore(Protocol):
    async def append(self, entry: AuditEntry) -> AuditEntry: ...

    async def list_for(
        self, tenant_id: str, user_id: str, *, limit: int = 50
    ) -> list[AuditEntry]: ...

    async def list_for_tenant(
        self, tenant_id: str, *, limit: int = 50, from_seq: int = 0
    ) -> list[AuditEntry]: ...

    async def verify_chain(self, tenant_id: str) -> AuditChainVerification: ...


class TenantStore(Protocol):
    async def get_tenant(self, tenant_id: str) -> Tenant | None: ...

    async def put_tenant(self, tenant: Tenant) -> None: ...

    async def get_quota(self, tenant_id: str) -> TenantQuota | None: ...

    async def put_quota(self, quota: TenantQuota) -> None: ...


class QuotaCounter(Protocol):
    async def counts(self, tenant_id: str, *, now: datetime) -> QuotaCounts: ...


class UsageReader(Protocol):
    async def summary(
        self, tenant_id: str, *, since: date, until: date | None = None
    ) -> UsageSummary: ...


class MemoryStore(Protocol):
    async def write(self, record: MemoryRecord, identity: IdentityContext) -> MemoryRecord: ...

    async def recall(self, query: MemoryQuery, identity: IdentityContext) -> list[MemoryRecord]: ...

    async def get(self, memory_id: str, identity: IdentityContext) -> MemoryRecord | None: ...

    async def list_for(
        self, identity: IdentityContext, *, limit: int = 50
    ) -> list[MemoryRecord]: ...

    async def find_by_source(
        self,
        identity: IdentityContext,
        *,
        task_id: str,
        event_seq: int,
        kind: str,
    ) -> MemoryRecord | None: ...

    async def forget(
        self, memory_id: str, identity: IdentityContext, *, now: datetime | None = None
    ) -> None: ...


class PolicyEngine(Protocol):
    def authorize(
        self, identity: IdentityContext, action: str, resource: dict[str, Any]
    ) -> bool: ...
