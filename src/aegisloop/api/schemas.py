from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from aegisloop.domain.enums import EventType, TaskStatus
from aegisloop.domain.models import Task, TaskEvent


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
