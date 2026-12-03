"""A fixed-size worker pool sharing one lease queue."""

import asyncio
from collections.abc import Awaitable, Callable

from aegisloop.application.ports import AttemptStore
from aegisloop.domain.models import Attempt
from aegisloop.execution.worker import AgentWorker

Handler = Callable[[Attempt], Awaitable[None]]


class WorkerPool:
    """N independent workers; each claim is atomic, so two never own one attempt."""

    def __init__(
        self,
        attempts: AttemptStore,
        handler: Handler,
        *,
        size: int,
        lease_seconds: int,
        heartbeat_interval_seconds: float,
        poll_interval_seconds: float = 2.0,
        worker_prefix: str = "worker",
    ) -> None:
        if size < 1:
            raise ValueError("worker pool size must be at least 1")
        self._attempts = attempts
        self._handler = handler
        self._size = size
        self._lease_seconds = lease_seconds
        self._heartbeat = heartbeat_interval_seconds
        self._poll = poll_interval_seconds
        self._prefix = worker_prefix
        self._stop = asyncio.Event()
        self._workers: list[AgentWorker] = []
        self._tasks: list[asyncio.Task] = []

    def start(self) -> None:
        self._stop.clear()
        self._workers = [
            AgentWorker(
                self._attempts,
                f"{self._prefix}-{index}",
                lease_seconds=self._lease_seconds,
                heartbeat_interval_seconds=self._heartbeat,
                handler=self._handler,
            )
            for index in range(self._size)
        ]
        self._tasks = [
            asyncio.create_task(
                worker.run_forever(poll_interval=self._poll, stop_event=self._stop),
                name=f"worker-{index}",
            )
            for index, worker in enumerate(self._workers)
        ]

    async def stop(self, grace_seconds: float = 30.0) -> None:
        self._stop.set()
        if not self._tasks:
            return
        done, pending = await asyncio.wait(self._tasks, timeout=grace_seconds)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        self._tasks = []

    async def __aenter__(self) -> "WorkerPool":
        self.start()
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> bool:
        await self.stop()
        return False
