"""Worker entry point: claim a lease, keep it alive, fence every commit.

The agent loop itself (planning, model calls, tools) is D3 work. This worker already
proves the hard part of D2: a process that loses its lease cannot write.
"""

from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from aegisloop.application.ports import AttemptStore
from aegisloop.domain.errors import StaleFencingToken
from aegisloop.domain.models import Attempt, utc_now

Handler = Callable[[Attempt], Awaitable[Any]]


class AgentWorker:
    def __init__(
        self,
        attempts: AttemptStore,
        worker_id: str,
        *,
        lease_seconds: int = 30,
        handler: Handler | None = None,
    ) -> None:
        self._attempts = attempts
        self._worker_id = worker_id
        self._lease_seconds = lease_seconds
        self._handler = handler

    async def run_once(self, now: datetime | None = None) -> Attempt | None:
        moment = now or utc_now()
        attempt = await self._attempts.claim(
            self._worker_id, now=moment, lease_seconds=self._lease_seconds
        )
        if attempt is None:
            return None

        try:
            renewed = await self._attempts.heartbeat(
                attempt.id,
                self._worker_id,
                attempt.fencing_token,
                now=moment,
                lease_seconds=self._lease_seconds,
            )
            if not renewed:
                raise StaleFencingToken("Lease was lost before work started")
            if self._handler is not None:
                await self._handler(attempt)
            await self._attempts.complete(attempt.id, self._worker_id, attempt.fencing_token)
        except StaleFencingToken:
            # Another worker owns this task now; leave its state untouched.
            raise
        return attempt


def main() -> None:
    print("AegisLoop Worker: claim/heartbeat/fencing is implemented; the agent loop lands in D3.")
