"""Trigger definition: a durable, tenant-owned schedule that creates tasks."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from aegisloop.domain.models import utc_now


class TriggerKind(StrEnum):
    INTERVAL = "interval"
    ONCE = "once"


@dataclass(slots=True)
class Trigger:
    tenant_id: str
    user_id: str
    goal: str
    scopes: tuple[str, ...]
    kind: TriggerKind = TriggerKind.INTERVAL
    interval_seconds: int = 3600
    next_run_at: datetime = field(default_factory=utc_now)
    enabled: bool = True
    harness_version: str = "h1-basic-v1"
    model_config: dict[str, Any] = field(default_factory=dict)
    budget: dict[str, int] = field(default_factory=dict)
    id: str = field(default_factory=lambda: str(uuid4()))
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)


__all__ = ["Trigger", "TriggerKind"]
