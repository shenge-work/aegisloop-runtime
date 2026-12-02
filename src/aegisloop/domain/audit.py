"""Append-only audit entries. Denials are recorded with the same weight as grants."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import uuid4


@dataclass(slots=True, frozen=True)
class AuditEntry:
    tenant_id: str
    user_id: str
    actor_subject: str
    action: str
    resource_type: str
    resource_id: str
    decision: str
    policy_version: str
    trace_id: str
    reason: str = ""
    id: str = field(default_factory=lambda: str(uuid4()))
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
