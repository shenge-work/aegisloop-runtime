import hashlib
import json
from typing import Any


def build_idempotency_key(tenant_id: str, task_id: str, step_seq: int, operation_name: str) -> str:
    if step_seq < 1 or not all((tenant_id, task_id, operation_name)):
        raise ValueError("A stable idempotency key requires tenant, task, step and operation")
    return f"{tenant_id}:{task_id}:{step_seq}:{operation_name}"


def request_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()
