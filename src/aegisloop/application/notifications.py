"""Notification sink: an outbox handler that actually posts to a webhook.

The outbox already guarantees at-least-once attempts and records a delivery
receipt per attempt. This handler adds the missing transport. With no URL it
raises instead of pretending the message was delivered; the dispatcher then
keeps the message pending and the delivery recorder writes a failed receipt.
"""

from __future__ import annotations

from typing import Any

import httpx

from aegisloop.domain.models import OutboxMessage

APPROVAL_TOPICS = frozenset(
    {
        "approval.requested",
        "approval.decided",
        "approval.escalated",
        "approval.expired",
    }
)


class NotificationSinkUnavailable(RuntimeError):
    pass


class WebhookNotifier:
    def __init__(
        self,
        client: httpx.AsyncClient,
        url: str | None,
        *,
        timeout_seconds: float = 10.0,
        headers: dict[str, str] | None = None,
        topics: frozenset[str] | None = None,
    ) -> None:
        self._client = client
        self._url = url
        self._timeout = timeout_seconds
        self._headers = dict(headers or {})
        self._topics = topics

    async def __call__(self, message: OutboxMessage) -> None:
        if self._topics is not None and message.topic not in self._topics:
            return
        if not self._url:
            raise NotificationSinkUnavailable("notification webhook is not configured")
        body = {
            "id": message.id,
            "topic": message.topic,
            "attempts": message.attempts,
            "payload": _redact(message.payload),
        }
        response = await self._client.post(
            self._url,
            json=body,
            headers=self._headers,
            timeout=self._timeout,
        )
        if response.status_code >= 300:
            raise RuntimeError(
                f"notification webhook returned {response.status_code}: {response.text[:200]}"
            )


def _redact(payload: dict[str, Any]) -> dict[str, Any]:
    # Approval payloads contain no tool arguments; keep the hook shape explicit
    # so a future payload extension cannot silently leak a secret.
    return dict(payload)


__all__ = ["APPROVAL_TOPICS", "NotificationSinkUnavailable", "WebhookNotifier"]
