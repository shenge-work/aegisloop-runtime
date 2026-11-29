from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class MemoryRecord:
    id: str
    tenant_id: str
    user_id: str
    kind: str
    content: str
    visibility: str
    memory_scope: str
    source_task_id: str
    source_event_seq: int
    confidence: float
    created_at: datetime
    supersedes: str | None = None
