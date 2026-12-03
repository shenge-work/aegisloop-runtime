"""Keep a lease alive for the whole handler, not just its first millisecond.

A worker that runs one long task must keep renewing the lease between steps. The
keeper owns that background loop so the handler can stay synchronous to its own
logic: it only has to call `assert_alive()` before a commit.
"""

import asyncio
from collections.abc import Callable
from contextlib import suppress
from datetime import datetime

from aegisloop.application.ports import AttemptStore
from aegisloop.domain.errors import StaleFencingToken
from aegisloop.domain.models import Attempt, utc_now


class LeaseKeeper:
    def __init__(
        self,
        attempts: AttemptStore,
        attempt: Attempt,
        *,
        interval_seconds: float,
        lease_seconds: int,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        if interval_seconds <= 0:
            raise ValueError("heartbeat interval must be positive")
        if attempt.lease_owner is None:
            raise StaleFencingToken("Attempt has no lease owner")
        self._attempts = attempts
        self._attempt = attempt
        self._interval = interval_seconds
        self._lease_seconds = lease_seconds
        self._clock = clock
        self.lost = asyncio.Event()
        self.heartbeats = 0
        self._stopped = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    @property
    def failed(self) -> bool:
        return self.lost.is_set()

    def assert_alive(self) -> None:
        if self.failed:
            raise StaleFencingToken("Lease was lost while the handler was running")

    async def wait_lost(self) -> None:
        await self.lost.wait()

    async def __aenter__(self) -> "LeaseKeeper":
        self._task = asyncio.create_task(self._beat(), name=f"lease-{self._attempt.id}")
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> bool:
        self._stopped.set()
        if self._task is not None:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
        return False

    async def _beat(self) -> None:
        while not self._stopped.is_set():
            try:
                await asyncio.wait_for(self._stopped.wait(), timeout=self._interval)
                return
            except TimeoutError:
                pass
            if self.lost.is_set():
                return
            renewed = await self._attempts.heartbeat(
                self._attempt.id,
                self._attempt.lease_owner or "",
                self._attempt.fencing_token,
                now=self._clock(),
                lease_seconds=self._lease_seconds,
            )
            if not renewed:
                self.lost.set()
                return
            self.heartbeats += 1
