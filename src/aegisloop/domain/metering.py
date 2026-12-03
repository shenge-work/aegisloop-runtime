"""Metering primitives: consumption is a fact written with the business event.

A meter event captures quantity and the unit price snapshot at the moment of use.
The amount is derived, never stored: `quantity * unit_price_micros`. Recomputing a
ledger therefore does not depend on today's price list, only on recorded facts.
"""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from uuid import uuid4


class MeterUnit(StrEnum):
    INPUT_TOKEN = "input_token"
    OUTPUT_TOKEN = "output_token"
    TOOL_CALL = "tool_call"
    STORAGE_BYTE = "storage_byte"
    WALL_MS = "wall_ms"


@dataclass(frozen=True, slots=True)
class MeterEvent:
    tenant_id: str
    task_id: str
    unit: MeterUnit
    quantity: int
    unit_price_micros: Decimal = Decimal("0")
    price_version: str = "unpriced"
    source: str = ""
    trace_id: str = ""
    step_seq: int = 0
    day: date = field(default_factory=lambda: datetime.now(UTC).date())
    id: str = field(default_factory=lambda: str(uuid4()))
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @property
    def amount_micros(self) -> int:
        if self.quantity < 0:
            return 0
        return int(Decimal(self.quantity) * self.unit_price_micros)


@dataclass(slots=True)
class UsageSummary:
    """Aggregated consumption for one tenant over a date range."""

    tenant_id: str
    input_tokens: int = 0
    output_tokens: int = 0
    tool_calls: int = 0
    storage_bytes: int = 0
    wall_ms: int = 0
    cost_micros: int = 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def add(self, event: MeterEvent) -> None:
        if event.unit is MeterUnit.INPUT_TOKEN:
            self.input_tokens += event.quantity
        elif event.unit is MeterUnit.OUTPUT_TOKEN:
            self.output_tokens += event.quantity
        elif event.unit is MeterUnit.TOOL_CALL:
            self.tool_calls += event.quantity
        elif event.unit is MeterUnit.STORAGE_BYTE:
            self.storage_bytes += event.quantity
        elif event.unit is MeterUnit.WALL_MS:
            self.wall_ms += event.quantity
        self.cost_micros += event.amount_micros


def model_usage_events(
    *,
    tenant_id: str,
    task_id: str,
    usage: dict[str, int],
    step_seq: int = 0,
    trace_id: str = "",
    source: str = "model",
    input_price_micros: Decimal = Decimal("0"),
    output_price_micros: Decimal = Decimal("0"),
    price_version: str = "unpriced",
) -> list[MeterEvent]:
    """Turn one provider usage record into meter events.

    Providers that already declare `cost_micros` are still metered by tokens: the
    ledger must be recomputable from quantities, not trusted provider totals.
    """

    events: list[MeterEvent] = []
    for unit, key, price in (
        (MeterUnit.INPUT_TOKEN, "input_tokens", input_price_micros),
        (MeterUnit.OUTPUT_TOKEN, "output_tokens", output_price_micros),
    ):
        quantity = max(0, int(usage.get(key, 0) or 0))
        if quantity == 0:
            continue
        events.append(
            MeterEvent(
                tenant_id=tenant_id,
                task_id=task_id,
                unit=unit,
                quantity=quantity,
                unit_price_micros=price,
                price_version=price_version,
                source=source,
                trace_id=trace_id,
                step_seq=step_seq,
            )
        )
    return events


__all__ = ["MeterEvent", "MeterUnit", "UsageSummary", "model_usage_events"]
