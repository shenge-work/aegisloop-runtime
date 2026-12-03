"""Delivery receipts: proof that an outbox message reached its sink."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from uuid import uuid4

from aegisloop.domain.models import utc_now


class DeliveryStatus(StrEnum):
    ATTEMPTED = "ATTEMPTED"
    DELIVERED = "DELIVERED"
    FAILED = "FAILED"


@dataclass(slots=True)
class DeliveryReceipt:
    outbox_id: str
    topic: str
    task_id: str | None = None
    tenant_id: str = ""
    user_id: str = ""
    in_reply_to: str | None = None
    status: DeliveryStatus = DeliveryStatus.ATTEMPTED
    attempts: int = 0
    last_error: str = ""
    attempted_at: datetime | None = None
    delivered_at: datetime | None = None
    id: str = field(default_factory=lambda: str(uuid4()))
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)


__all__ = ["DeliveryReceipt", "DeliveryStatus"]
