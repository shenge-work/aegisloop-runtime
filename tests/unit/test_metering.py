"""Metering: quantities are facts, amounts are derived, ledger rebuilds identically."""

from datetime import date
from decimal import Decimal

import pytest

from aegisloop.application.metering import MeteringService
from aegisloop.domain.metering import MeterEvent, MeterUnit, model_usage_events
from aegisloop.infrastructure.persistence.kernel import InMemoryMeterStore


def test_amount_is_quantity_times_frozen_unit_price() -> None:
    events = model_usage_events(
        tenant_id="tenant-a",
        task_id="task-1",
        usage={"input_tokens": 1000, "output_tokens": 200},
        input_price_micros=Decimal("1.5"),
        output_price_micros=Decimal("4.0"),
        price_version="settings-v1",
    )
    assert [event.unit for event in events] == [MeterUnit.INPUT_TOKEN, MeterUnit.OUTPUT_TOKEN]
    assert events[0].amount_micros == 1500
    assert events[1].amount_micros == 800
    assert events[0].price_version == "settings-v1"


def test_zero_quantities_are_not_metred() -> None:
    events = model_usage_events(
        tenant_id="tenant-a",
        task_id="task-1",
        usage={"input_tokens": 0, "output_tokens": 0},
    )
    assert events == []


def test_service_freezes_price_at_construction() -> None:
    service = MeteringService(input_price_micros=Decimal("2"), output_price_micros=Decimal("3"))
    first = service.model_usage("tenant-a", task_id="t1", usage={"input_tokens": 10})
    assert first[0].unit_price_micros == Decimal("2")
    assert first[0].amount_micros == 20


async def test_ledger_matches_rebuilt_facts() -> None:
    store = InMemoryMeterStore()
    service = MeteringService(input_price_micros=Decimal("1"), output_price_micros=Decimal("2"))

    await store.record(
        service.model_usage(
            "tenant-a",
            task_id="t1",
            usage={"input_tokens": 100, "output_tokens": 50},
            step_seq=1,
        )
    )
    await store.record(
        service.model_usage(
            "tenant-b",
            task_id="t2",
            usage={"input_tokens": 200, "output_tokens": 0},
            step_seq=1,
        )
    )

    summary = await store.summary("tenant-a", since=date.min)
    assert summary.total_tokens == 150
    assert summary.cost_micros == 100 + 100

    rebuilt = await store.rebuild_ledger()
    rebuilt_cost = sum(
        row.cost_micros for (tenant, _day), row in rebuilt.items() if tenant == "tenant-a"
    )
    assert rebuilt_cost == summary.cost_micros


async def test_summary_respects_the_date_window() -> None:
    store = InMemoryMeterStore()
    await store.record(
        model_usage_events(
            tenant_id="tenant-a",
            task_id="t1",
            usage={"input_tokens": 10},
            price_version="v1",
        )
    )
    summary = await store.summary("tenant-a", since=date.max)
    assert summary.total_tokens == 0


@pytest.mark.parametrize("unit", list(MeterUnit))
async def test_every_unit_is_recorded(unit: MeterUnit) -> None:
    store = InMemoryMeterStore()
    await store.record([MeterEvent(tenant_id="t", task_id="t1", unit=unit, quantity=7)])
    summary = await store.summary("t", since=date.min)
    assert summary.cost_micros == 0
    total = (
        summary.input_tokens
        + summary.output_tokens
        + summary.tool_calls
        + summary.storage_bytes
        + summary.wall_ms
    )
    assert total == 7
