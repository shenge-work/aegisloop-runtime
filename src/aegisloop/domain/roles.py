"""Persisted tenant role grant.

The grant is a durable row, while the evaluator still works on an in-memory
snapshot. This keeps authorization synchronous and the write path explicit.
"""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class RoleGrant:
    tenant_id: str
    subject: str
    role: str
    granted_by: str
    created_at: datetime


__all__ = ["RoleGrant"]
