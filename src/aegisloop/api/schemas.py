from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from aegisloop.domain.enums import EventType, TaskStatus
from aegisloop.domain.models import Task, TaskEvent
from aegisloop.domain.plan import PlanProposal, PlanStatus


class TaskCreateRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    goal: str = Field(min_length=1, max_length=10_000)
    client_request_id: str = Field(min_length=1, max_length=100)
    harness_version: str = Field(default="h1-basic-v1", min_length=1, max_length=100)
    model: dict[str, Any] = Field(
        default_factory=lambda: {"provider": "deepseek", "model": "deepseek-flash"},
        alias="model_config",
    )
    budget: dict[str, int] = Field(
        default_factory=lambda: {"max_tokens": 60_000, "max_tool_calls": 20}
    )


class TaskResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str
    tenant_id: str
    user_id: str
    goal: str
    status: TaskStatus
    harness_version: str
    model: dict[str, Any] = Field(alias="model_config")
    budget: dict[str, int]
    version: int
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_domain(cls, task: Task) -> "TaskResponse":
        return cls(
            id=task.id,
            tenant_id=task.tenant_id,
            user_id=task.user_id,
            goal=task.goal,
            status=task.status,
            harness_version=task.harness_version,
            model=task.model_config,
            budget=task.budget,
            version=task.version,
            created_at=task.created_at,
            updated_at=task.updated_at,
        )


class EventResponse(BaseModel):
    event_id: str
    task_id: str
    event_seq: int
    event_type: EventType
    payload: dict[str, Any]
    schema_version: int
    fencing_token: int
    created_at: datetime

    @classmethod
    def from_domain(cls, event: TaskEvent) -> "EventResponse":
        return cls(
            event_id=event.event_id,
            task_id=event.task_id,
            event_seq=event.event_seq,
            event_type=event.event_type,
            payload=event.payload,
            schema_version=event.schema_version,
            fencing_token=event.fencing_token,
            created_at=event.created_at,
        )


class ApprovalRequest(BaseModel):
    action: str
    required_scope: str
    trace_id: str = ""


class ApprovalDecisionRequest(BaseModel):
    approve: bool
    trace_id: str = ""


class ApprovalResponse(BaseModel):
    id: str
    task_id: str
    status: str
    action: str
    required_scope: str
    expires_at: datetime
    trace_id: str = Field(default="")

    @classmethod
    def from_domain(cls, approval) -> "ApprovalResponse":
        return cls(
            id=approval.id,
            task_id=approval.task_id,
            status=approval.status.value,
            action=approval.action,
            required_scope=approval.required_scope,
            expires_at=approval.expires_at,
            trace_id=approval.trace_id,
        )


class QuotaPayload(BaseModel):
    max_concurrent_tasks: int = Field(default=8, ge=0)
    max_tasks_per_day: int = Field(default=500, ge=0)
    max_tokens_per_month: int = Field(default=50_000_000, ge=0)
    max_cost_micros_per_month: int = Field(default=50_000_000, ge=0)


class TenantCreateRequest(BaseModel):
    id: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=200)
    plan: str = Field(default="dev", max_length=50)
    isolation_mode: str = Field(default="shared-schema", max_length=50)
    quota: QuotaPayload = Field(default_factory=QuotaPayload)


class QuotaUpdateRequest(BaseModel):
    quota: QuotaPayload


class TenantResponse(BaseModel):
    id: str
    name: str
    plan: str
    isolation_mode: str
    status: str
    quota: QuotaPayload

    @classmethod
    def from_domain(cls, tenant, quota) -> "TenantResponse":
        return cls(
            id=tenant.id,
            name=tenant.name,
            plan=tenant.plan,
            isolation_mode=tenant.isolation_mode,
            status=tenant.status,
            quota=QuotaPayload(
                max_concurrent_tasks=quota.max_concurrent_tasks,
                max_tasks_per_day=quota.max_tasks_per_day,
                max_tokens_per_month=quota.max_tokens_per_month,
                max_cost_micros_per_month=quota.max_cost_micros_per_month,
            ),
        )


class UsageResponse(BaseModel):
    tenant_id: str
    since: str
    until: str | None
    input_tokens: int
    output_tokens: int
    total_tokens: int
    tool_calls: int
    storage_bytes: int
    wall_ms: int
    cost_micros: int


class MemoryResponse(BaseModel):
    id: str
    kind: str
    content: str
    visibility: str
    memory_scope: str
    source_task_id: str
    source_event_seq: int
    confidence: float
    created_at: datetime
    superseded_by: str | None

    @classmethod
    def from_domain(cls, record) -> "MemoryResponse":
        return cls(
            id=record.id,
            kind=record.kind,
            content=record.content,
            visibility=record.visibility,
            memory_scope=record.memory_scope,
            source_task_id=record.source_task_id,
            source_event_seq=record.source_event_seq,
            confidence=record.confidence,
            created_at=record.created_at,
            superseded_by=record.superseded_by,
        )


class AuditEntryResponse(BaseModel):
    id: str
    tenant_id: str
    user_id: str
    actor_subject: str
    action: str
    resource_type: str
    resource_id: str
    decision: str
    reason: str
    policy_version: str
    trace_id: str
    created_at: datetime
    chain_seq: int
    prev_hash: str
    entry_hash: str

    @classmethod
    def from_domain(cls, entry) -> "AuditEntryResponse":
        return cls(
            id=entry.id,
            tenant_id=entry.tenant_id,
            user_id=entry.user_id,
            actor_subject=entry.actor_subject,
            action=entry.action,
            resource_type=entry.resource_type,
            resource_id=entry.resource_id,
            decision=entry.decision,
            reason=entry.reason,
            policy_version=entry.policy_version,
            trace_id=entry.trace_id,
            created_at=entry.created_at,
            chain_seq=entry.chain_seq,
            prev_hash=entry.prev_hash,
            entry_hash=entry.entry_hash,
        )


class AuditVerificationResponse(BaseModel):
    tenant_id: str
    checked: int
    ok: bool
    broken_at_seq: int | None
    reason: str
    unchained_entries: int


class TriggerCreateRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    goal: str = Field(min_length=1, max_length=10_000)
    kind: Literal["interval", "once"] = "interval"
    interval_seconds: int = Field(default=3_600, ge=5)
    start_at: datetime | None = None
    harness_version: str = Field(default="h1-basic-v1", min_length=1, max_length=100)
    model: dict[str, Any] = Field(
        default_factory=lambda: {"provider": "fake"}, alias="model_config"
    )
    budget: dict[str, int] = Field(
        default_factory=lambda: {"max_tokens": 60_000, "max_tool_calls": 20}
    )


class TriggerResponse(BaseModel):
    id: str
    tenant_id: str
    user_id: str
    goal: str
    kind: str
    interval_seconds: int
    next_run_at: datetime
    enabled: bool
    created_at: datetime

    @classmethod
    def from_domain(cls, trigger) -> "TriggerResponse":
        return cls(
            id=trigger.id,
            tenant_id=trigger.tenant_id,
            user_id=trigger.user_id,
            goal=trigger.goal,
            kind=trigger.kind.value,
            interval_seconds=trigger.interval_seconds,
            next_run_at=trigger.next_run_at,
            enabled=trigger.enabled,
            created_at=trigger.created_at,
        )


class TraceEventResponse(BaseModel):
    event_seq: int
    event_type: EventType
    at: datetime
    payload: dict[str, Any]


class TaskTraceResponse(BaseModel):
    task_id: str
    trace_id: str
    status: TaskStatus
    started_at: datetime
    finished_at: datetime | None
    duration_ms: int
    events: list[TraceEventResponse]

    @classmethod
    def from_events(cls, task, events) -> "TaskTraceResponse":
        trace_id = ""
        for event in events:
            value = (event.payload or {}).get("trace_id")
            if value:
                trace_id = value
                break
        started = events[0].created_at if events else task.created_at
        terminal_events = {
            EventType.TASK_SUCCEEDED,
            EventType.TASK_FAILED,
            EventType.TASK_CANCELED,
            EventType.APPROVAL_EXPIRED,
        }
        terminal_statuses = {
            TaskStatus.SUCCEEDED,
            TaskStatus.FAILED,
            TaskStatus.CANCELED,
        }
        finished_event = next(
            (event for event in reversed(events) if event.event_type in terminal_events),
            None,
        )
        finished = (
            finished_event.created_at
            if task.status in terminal_statuses and finished_event is not None
            else None
        )
        duration_ms = (
            int((finished - started).total_seconds() * 1000) if finished is not None else 0
        )
        return cls(
            task_id=task.id,
            trace_id=trace_id,
            status=task.status,
            started_at=started,
            finished_at=finished,
            duration_ms=duration_ms,
            events=[
                TraceEventResponse(
                    event_seq=event.event_seq,
                    event_type=event.event_type,
                    at=event.created_at,
                    payload=event.payload,
                )
                for event in events
            ],
        )


class PlanCreateRequest(BaseModel):
    goal: str = Field(min_length=1, max_length=10_000)
    steps: list[dict[str, Any]] = Field(min_length=1, max_length=20)
    harness_version: str = Field(default="h1-basic-v1", min_length=1, max_length=100)
    model_options: dict[str, Any] = Field(default_factory=lambda: {"provider": "fake"})
    budget: dict[str, int] = Field(
        default_factory=lambda: {"max_tokens": 60000, "max_tool_calls": 20}
    )


class PlanDecisionRequest(BaseModel):
    approve: bool
    message: str = ""


class PlanResponse(BaseModel):
    id: str
    tenant_id: str
    user_id: str
    subject: str
    scopes: list[str]
    roles: list[str]
    goal: str
    steps: list[dict[str, Any]]
    status: PlanStatus
    expires_at: datetime
    harness_version: str
    model_options: dict[str, Any]
    budget: dict[str, int]
    task_id: str | None
    result: dict[str, Any] | None
    rejection_reason: str
    decided_by: str | None
    decided_at: datetime | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_domain(cls, plan: PlanProposal) -> "PlanResponse":
        return cls(
            id=plan.id,
            tenant_id=plan.tenant_id,
            user_id=plan.user_id,
            subject=plan.subject,
            scopes=list(plan.scopes),
            roles=list(plan.roles),
            goal=plan.goal,
            steps=plan.steps,
            status=plan.status,
            expires_at=plan.expires_at,
            harness_version=plan.harness_version,
            model_options=plan.model_config,
            budget=plan.budget,
            task_id=plan.task_id,
            result=plan.result,
            rejection_reason=plan.rejection_reason,
            decided_by=plan.decided_by,
            decided_at=plan.decided_at,
            created_at=plan.created_at,
            updated_at=plan.updated_at,
        )


class RoleGrantRequest(BaseModel):
    tenant_id: str = Field(min_length=1, max_length=100)
    subject: str = Field(min_length=1, max_length=200)
    role: Literal["owner", "operator", "approver", "viewer", "auditor"]


class RoleGrantResponse(BaseModel):
    tenant_id: str
    subject: str
    role: str
    granted_by: str
    created_at: datetime

    @classmethod
    def from_domain(cls, grant) -> "RoleGrantResponse":
        return cls(
            tenant_id=grant.tenant_id,
            subject=grant.subject,
            role=grant.role,
            granted_by=grant.granted_by,
            created_at=grant.created_at,
        )
