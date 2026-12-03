"""Delivery receipts: attempts are recorded before the sink, failures stay pending."""

from aegisloop.application.delivery import DeliveryRecorder
from aegisloop.application.outbox import OutboxDispatcher
from aegisloop.domain.delivery import DeliveryStatus
from aegisloop.domain.models import utc_now
from aegisloop.infrastructure.persistence.delivery import InMemoryDeliveryStore
from aegisloop.infrastructure.persistence.governance import InMemoryAuditStore
from aegisloop.infrastructure.persistence.outbox import InMemoryOutboxStore


async def test_success_closes_the_receipt_and_audit_chain() -> None:
    outbox = InMemoryOutboxStore()
    message_id = await outbox.enqueue("task.created", {"task_id": "t-1"}, now=utc_now())
    receipts = InMemoryDeliveryStore()
    audit = InMemoryAuditStore()
    recorder = DeliveryRecorder(receipts, audit=audit)

    async def handler(_message) -> None:
        return None

    dispatcher = OutboxDispatcher(outbox, handler, delivery=recorder)
    assert await dispatcher.drain() == 1

    receipt = await receipts.get(message_id)
    assert receipt is not None
    assert receipt.status is DeliveryStatus.DELIVERED
    assert receipt.attempts == 1
    assert receipt.delivered_at is not None
    verification = await audit.verify_chain("system")
    assert verification.ok
    assert verification.checked == 2


async def test_failure_keeps_message_pending_and_records_every_attempt() -> None:
    outbox = InMemoryOutboxStore()
    message_id = await outbox.enqueue("task.created", {"task_id": "t-2"}, now=utc_now())
    receipts = InMemoryDeliveryStore()
    audit = InMemoryAuditStore()
    recorder = DeliveryRecorder(receipts, audit=audit)
    calls = {"n": 0}

    async def flaky(_message) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("sink offline")

    dispatcher = OutboxDispatcher(outbox, flaky, delivery=recorder, continue_on_error=True)
    assert await dispatcher.drain() == 0
    pending = await outbox.pending(limit=10)
    assert len(pending) == 1 and pending[0].attempts == 1
    failed = await receipts.get(message_id)
    assert failed is not None and failed.status is DeliveryStatus.FAILED
    assert failed.last_error == "sink offline"

    assert await dispatcher.drain() == 1
    delivered = await receipts.get(message_id)
    assert delivered is not None
    assert delivered.status is DeliveryStatus.DELIVERED
    assert delivered.attempts == 2
    verification = await audit.verify_chain("system")
    assert verification.ok
    assert verification.checked == 4
