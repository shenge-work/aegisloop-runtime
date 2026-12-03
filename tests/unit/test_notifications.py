"""Webhook sink: real posts, and honest failure when no sink is configured."""

import json

import httpx

from aegisloop.application.delivery import DeliveryRecorder
from aegisloop.application.notifications import (
    APPROVAL_TOPICS,
    NotificationSinkUnavailable,
    WebhookNotifier,
)
from aegisloop.application.outbox import OutboxDispatcher
from aegisloop.domain.delivery import DeliveryStatus
from aegisloop.domain.models import OutboxMessage, utc_now
from aegisloop.infrastructure.persistence.delivery import InMemoryDeliveryStore
from aegisloop.infrastructure.persistence.governance import InMemoryAuditStore
from aegisloop.infrastructure.persistence.outbox import InMemoryOutboxStore


def _message() -> OutboxMessage:
    return OutboxMessage(
        topic="approval.requested",
        payload={"approval_id": "a-1"},
        id="m-1",
        attempts=0,
        published_at=None,
        created_at=utc_now(),
    )


async def test_webhook_posts_the_outbox_message() -> None:
    seen: list[dict] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(204)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        notifier = WebhookNotifier(client, "https://hooks.example.test/approval")
        await notifier(_message())

    assert seen == [
        {
            "id": "m-1",
            "topic": "approval.requested",
            "attempts": 0,
            "payload": {"approval_id": "a-1"},
        }
    ]


async def test_webhook_rejects_error_status() -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="unavailable")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        notifier = WebhookNotifier(client, "https://hooks.example.test/approval")
        try:
            await notifier(_message())
        except RuntimeError as exc:
            assert "503" in str(exc)
        else:
            raise AssertionError("a 503 response must fail the delivery")


async def test_no_sink_keeps_the_message_pending_and_records_failure() -> None:
    outbox = InMemoryOutboxStore()
    message_id = await outbox.enqueue("approval.requested", {"approval_id": "a-1"}, now=utc_now())
    receipts = InMemoryDeliveryStore()
    audit = InMemoryAuditStore()
    recorder = DeliveryRecorder(receipts, audit=audit)

    async with httpx.AsyncClient() as client:
        dispatcher = OutboxDispatcher(
            outbox,
            WebhookNotifier(client, None),
            delivery=recorder,
            continue_on_error=True,
        )
        assert await dispatcher.drain() == 0

    pending = await outbox.pending(limit=10)
    assert len(pending) == 1
    assert pending[0].published_at is None
    receipt = await receipts.get(message_id)
    assert receipt is not None
    assert receipt.status is DeliveryStatus.FAILED
    assert "not configured" in receipt.last_error


async def test_non_approval_topics_are_not_sent_to_the_webhook() -> None:
    async def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("task.created must not reach the approval webhook")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        notifier = WebhookNotifier(
            client, "https://hooks.example.test/approval", topics=APPROVAL_TOPICS
        )
        message = OutboxMessage(
            topic="task.created",
            payload={"task_id": "t-1"},
            id="m-2",
            attempts=0,
            published_at=None,
            created_at=utc_now(),
        )
        await notifier(message)


async def test_no_sink_error_is_explicit() -> None:
    async with httpx.AsyncClient() as client:
        notifier = WebhookNotifier(client, None)
        try:
            await notifier(_message())
        except NotificationSinkUnavailable as exc:
            assert "not configured" in str(exc)
        else:
            raise AssertionError("missing sink must raise")
