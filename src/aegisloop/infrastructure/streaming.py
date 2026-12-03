"""Wake-ups for SSE streams.

PostgreSQL uses a trigger on ``task_events`` and LISTEN/NOTIFY, so a commit in any
process wakes the stream. The in-memory adapter signals in-process appends
directly. Both expose the same per-stream subscription; a ``None`` listener keeps
the old fixed-interval polling for small unit tests.
"""

import asyncio
from contextlib import suppress


class StreamSubscription:
    """One wake-up channel per SSE watcher, so no watcher clears another's flag."""

    def __init__(self, listener: "MemoryEventListener", task_id: str) -> None:
        self._listener = listener
        self.task_id = task_id
        self._event = asyncio.Event()
        self._closed = False

    def wake(self) -> None:
        if not self._closed:
            self._event.set()

    async def wait(self, wait_seconds: float) -> bool:
        if self._closed:
            return False
        if self._event.is_set():
            self._event.clear()
            return True
        try:
            await asyncio.wait_for(self._event.wait(), wait_seconds)
        except TimeoutError:
            return False
        self._event.clear()
        return True

    def close(self) -> None:
        self._closed = True
        self._listener._remove(self)


class MemoryEventListener:
    def __init__(self) -> None:
        self._subscriptions: dict[str, set[StreamSubscription]] = {}

    def subscribe(self, task_id: str) -> StreamSubscription:
        subscription = StreamSubscription(self, task_id)
        self._subscriptions.setdefault(task_id, set()).add(subscription)
        return subscription

    def publish(self, task_id: str) -> None:
        for subscription in list(self._subscriptions.get(task_id, ())):
            subscription.wake()

    def _remove(self, subscription: StreamSubscription) -> None:
        rows = self._subscriptions.get(subscription.task_id)
        if rows is None:
            return
        rows.discard(subscription)
        if not rows:
            self._subscriptions.pop(subscription.task_id, None)

    def _wake_all(self) -> None:
        for rows in list(self._subscriptions.values()):
            for subscription in list(rows):
                subscription.wake()

    async def wait(self, task_id: str, wait_seconds: float) -> bool:
        subscription = self.subscribe(task_id)
        try:
            return await subscription.wait(wait_seconds)
        finally:
            subscription.close()


class PostgresEventListener(MemoryEventListener):
    def __init__(self, database_url: str) -> None:
        super().__init__()
        self._dsn = database_url.replace("postgresql+asyncpg://", "postgresql://", 1)
        self._connection = None
        self._connect_lock = asyncio.Lock()
        self._closed = False
        self._supervisor: asyncio.Task[None] | None = None

    async def _ensure_connected(self) -> None:
        if self._connection is not None and not self._connection.is_closed():
            return
        async with self._connect_lock:
            if self._connection is not None and not self._connection.is_closed():
                return
            await self._connect()
            self._start_supervisor()

    async def _connect(self) -> None:
        import asyncpg

        self._connection = await asyncpg.connect(self._dsn)
        await self._connection.add_listener(CHANNEL, self._on_notification)

    def _start_supervisor(self) -> None:
        if self._supervisor is None or self._supervisor.done():
            self._supervisor = asyncio.create_task(self._supervise())

    async def _supervise(self) -> None:
        """Reconnect after a dropped LISTEN connection and wake every stream.

        NOTIFY is fire-and-forget: a commit during the gap has no listener. The
        wake-up makes each stream re-read its cursor from the database, so the
        event is recovered from storage rather than from the notification.
        """
        delay = 0.5
        while not self._closed:
            await asyncio.sleep(0.5)
            if self._connection is not None and not self._connection.is_closed():
                delay = 0.5
                continue
            async with self._connect_lock:
                if self._closed:
                    return
                while not self._closed:
                    try:
                        await self._connect()
                        self._wake_all()
                        delay = 0.5
                        break
                    except Exception:
                        await asyncio.sleep(delay)
                        delay = min(delay * 2, 8.0)

    def _on_notification(self, _connection, _pid, _channel, payload: str) -> None:
        self.publish(payload)

    async def wait(self, task_id: str, wait_seconds: float) -> bool:
        await self._ensure_connected()
        return await super().wait(task_id, wait_seconds)

    async def close(self) -> None:
        self._closed = True
        if self._supervisor is not None:
            self._supervisor.cancel()
            with suppress(asyncio.CancelledError):
                await self._supervisor
            self._supervisor = None
        if self._connection is not None and not self._connection.is_closed():
            await self._connection.close()
        self._connection = None


CHANNEL = "aegisloop_events"
