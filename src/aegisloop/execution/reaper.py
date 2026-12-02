"""Expired lease recovery."""

from datetime import datetime

from aegisloop.application.ports import AttemptStore
from aegisloop.domain.models import utc_now


class Reaper:
    """Reclaims attempts whose lease expired without a worker completing them."""

    def __init__(self, attempts: AttemptStore) -> None:
        self._attempts = attempts

    async def reclaim_expired(self, now: datetime | None = None) -> int:
        return await self._attempts.reap(now=now or utc_now())
