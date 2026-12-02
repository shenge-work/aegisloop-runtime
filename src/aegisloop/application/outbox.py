"""Outbox dispatch: at-least-once delivery, confirmed only after the handler returns."""

from collections.abc import Awaitable, Callable
from datetime import datetime

from aegisloop.application.ports import OutboxStore
from aegisloop.domain.models import OutboxMessage, utc_now

Handler = Callable[[OutboxMessage], Awaitable[None]]


class OutboxDispatcher:
    def __init__(
        self,
        store: OutboxStore,
        handler: Handler,
        *,
        batch_size: int = 50,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._store = store
        self._handler = handler
        self._batch_size = batch_size
        self._clock = clock

    async def drain(self) -> int:
        """Publish pending messages. A handler failure leaves the message pending."""
        published = 0
        for message in await self._store.pending(limit=self._batch_size):
            await self._store.record_attempt(message.id, now=self._clock())
            try:
                await self._handler(message)
            except Exception:
                raise
            await self._store.confirm(message.id, now=self._clock())
            published += 1
        return published
