"""Approvals: an explicit, time-boxed gate in front of a risky action."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from uuid import uuid4

from aegisloop.domain.errors import DomainError


class ApprovalStatus(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    CONSUMED = "CONSUMED"


class ApprovalRejected(DomainError):
    pass


@dataclass(slots=True, frozen=True)
class Approval:
    task_id: str
    tenant_id: str
    user_id: str
    action: str
    required_scope: str
    expires_at: datetime
    policy_version: str
    trace_id: str
    id: str = field(default_factory=lambda: str(uuid4()))
    status: ApprovalStatus = ApprovalStatus.PENDING
    requested_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    decided_by: str | None = None
    decided_at: datetime | None = None
    escalated_to: str | None = None
    escalated_at: datetime | None = None
