"""Worker entry point: claim a lease, keep it alive, fence every commit.

The loop is deliberately boring: claim, mark RUNNING, run the handler under a
renewed lease, then complete. If the lease dies mid-handler the worker cancels its
own work and refuses to complete, because another worker may already own the task.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import datetime
from typing import Any

from aegisloop.application.ports import AttemptStore
from aegisloop.domain.errors import StaleFencingToken
from aegisloop.domain.models import Attempt, utc_now
from aegisloop.execution.lease_keeper import LeaseKeeper

Handler = Callable[[Attempt], Awaitable[Any]]
logger = logging.getLogger(__name__)


class AgentWorker:
    def __init__(
        self,
        attempts: AttemptStore,
        worker_id: str,
        *,
        lease_seconds: int = 60,
        heartbeat_interval_seconds: float | None = None,
        handler: Handler | None = None,
    ) -> None:
        self._attempts = attempts
        self._worker_id = worker_id
        self._lease_seconds = lease_seconds
        self._heartbeat_interval = heartbeat_interval_seconds or max(1.0, lease_seconds / 3)
        self._handler = handler

    async def run_once(self, now: datetime | None = None) -> Attempt | None:
        moment = now or utc_now()
        attempt = await self._attempts.claim(
            self._worker_id, now=moment, lease_seconds=self._lease_seconds
        )
        if attempt is None:
            return None

        marked = await self._attempts.mark_running(
            attempt.id, self._worker_id, attempt.fencing_token, now=moment
        )
        if not marked:
            raise StaleFencingToken("Lease was lost before work started")

        keeper = LeaseKeeper(
            self._attempts,
            attempt,
            interval_seconds=self._heartbeat_interval,
            lease_seconds=self._lease_seconds,
        )
        async with keeper:
            if self._handler is not None:
                await self._run_handler(attempt, keeper)
            keeper.assert_alive()

        completed = await self._attempts.complete(
            attempt.id, self._worker_id, attempt.fencing_token
        )
        if not completed:
            raise StaleFencingToken("Lease was lost before the attempt completed")
        return attempt

    async def run_forever(
        self,
        *,
        poll_interval: float = 2.0,
        stop_event: asyncio.Event | None = None,
    ) -> None:
        stop = stop_event or asyncio.Event()
        while not stop.is_set():
            worked = False
            try:
                worked = await self.run_once() is not None
            except StaleFencingToken:
                logger.warning("worker %s lost its lease; will retry", self._worker_id)
            except Exception:
                logger.exception("worker %s failed an attempt", self._worker_id)
            if worked:
                continue
            try:
                await asyncio.wait_for(stop.wait(), timeout=poll_interval)
            except TimeoutError:
                pass

    async def _run_handler(self, attempt: Attempt, keeper: LeaseKeeper) -> None:
        assert self._handler is not None
        work = asyncio.create_task(self._handler(attempt), name=f"task-{attempt.task_id}")
        lost = asyncio.create_task(keeper.wait_lost(), name=f"lost-{attempt.id}")
        done, _ = await asyncio.wait({work, lost}, return_when=asyncio.FIRST_COMPLETED)

        if work in done:
            lost.cancel()
            with suppress(asyncio.CancelledError):
                await lost
            await work
            return

        work.cancel()
        with suppress(asyncio.CancelledError):
            await work
        raise StaleFencingToken("Lease was lost while the handler was running")


def main() -> None:
    from aegisloop.core.config import get_settings
    from aegisloop.execution.daemon import run_daemon

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        asyncio.run(run_daemon(get_settings()))
    except KeyboardInterrupt:
        pass
