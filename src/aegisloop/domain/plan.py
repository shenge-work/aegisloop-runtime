"""A plan-level approval object: approve the work, then dispatch the task."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from aegisloop.domain.models import utc_now


class PlanStatus(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    DISPATCHED = "DISPATCHED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    FAILED = "FAILED"


@dataclass(slots=True)
class PlanProposal:
    tenant_id: str
    user_id: str
    subject: str
    scopes: tuple[str, ...]
    roles: tuple[str, ...]
    goal: str
    steps: list[dict[str, Any]]
    expires_at: datetime
    harness_version: str = "h1-basic-v1"
    model_config: dict[str, Any] = field(default_factory=dict)
    budget: dict[str, int] = field(default_factory=dict)
    status: PlanStatus = PlanStatus.PENDING
    task_id: str | None = None
    result: dict[str, Any] | None = None
    rejection_reason: str = ""
    decided_by: str | None = None
    decided_at: datetime | None = None
    id: str = field(default_factory=lambda: str(uuid4()))
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)

    def dispatch_goal(self) -> str:
        lines = [self.goal.rstrip(), "", "Approved plan:"]
        for index, step in enumerate(self.steps, start=1):
            label = str(step.get("title") or step.get("action") or f"step {index}")
            lines.append(f"{index}. {label}")
        return "\n".join(lines)


__all__ = ["PlanProposal", "PlanStatus"]
