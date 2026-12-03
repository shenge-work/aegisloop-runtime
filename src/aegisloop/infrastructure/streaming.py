"""Wake-ups for SSE streams.

PostgreSQL uses a trigger on ``task_events`` and LISTEN/NOTIFY, so a commit in any
process wakes the stream. The in-memory adapter signals in-process appends
directly. Both expose the same ``wait`` contract; a ``None`` listener keeps the
old fixed-interval polling for small unit tests.
"""

import asyncio

CHANNEL = "aegisloop_events"


class MemoryEventListener:
    def __init__(self) -> None:
        self._signals: dict[str, asyncio.Event] = {}

    def publish(self, task_id: str) -> None:
        self._signals.setdefault(task_id, asyncio.Event()).set()

    async def wait(self, task_id: str, wait_seconds: float) -> bool:
        signal = self._signals.setdefault(task_id, asyncio.Event())
        if signal.is_set():
            signal.clear()
            return True
        try:
            await asyncio.wait_for(signal.wait(), wait_seconds)
        except TimeoutError:
            return False
        signal.clear()
        return True


class PostgresEventListener:
    def __init__(self, database_url: str) -> None:
        self._dsn = database_url.replace("postgresql+asyncpg://", "postgresql://", 1)
        self._connection = None
        self._signals: dict[str, asyncio.Event] = {}
        self._lock = asyncio.Lock()

    async def _ensure_connected(self) -> None:
        if self._connection is not None and not self._connection.is_closed():
            return
        async with self._lock:
            if self._connection is not None and not self._connection.is_closed():
                return
            import asyncpg

            self._connection = await asyncpg.connect(self._dsn)
            await self._connection.add_listener(CHANNEL, self._on_notification)

    def _on_notification(self, _connection, _pid, _channel, payload: str) -> None:
        self._signals.setdefault(payload, asyncio.Event()).set()

    async def wait(self, task_id: str, wait_seconds: float) -> bool:
        await self._ensure_connected()
        signal = self._signals.setdefault(task_id, asyncio.Event())
        if signal.is_set():
            signal.clear()
            return True
        try:
            await asyncio.wait_for(signal.wait(), wait_seconds)
        except TimeoutError:
            return False
        signal.clear()
        return True

    async def close(self) -> None:
        if self._connection is not None and not self._connection.is_closed():
            await self._connection.close()
        self._connection = None
