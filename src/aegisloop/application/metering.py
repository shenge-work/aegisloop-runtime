"""Turn provider usage into meter events.

Prices are read once at construction and frozen into each event. A later price
change affects new events only, so replaying an old task never re-prices it.
"""

from decimal import Decimal

from aegisloop.domain.metering import MeterEvent, model_usage_events


class MeteringService:
    def __init__(
        self,
        *,
        input_price_micros: Decimal | float | str = Decimal("0"),
        output_price_micros: Decimal | float | str = Decimal("0"),
        price_version: str = "settings-v1",
    ) -> None:
        self._input = Decimal(str(input_price_micros))
        self._output = Decimal(str(output_price_micros))
        self._price_version = price_version

    def model_usage(
        self,
        tenant_id: str,
        *,
        task_id: str,
        usage: dict[str, int],
        step_seq: int = 0,
        trace_id: str = "",
        source: str = "model",
    ) -> list[MeterEvent]:
        return model_usage_events(
            tenant_id=tenant_id,
            task_id=task_id,
            usage=usage,
            step_seq=step_seq,
            trace_id=trace_id,
            source=source,
            input_price_micros=self._input,
            output_price_micros=self._output,
            price_version=self._price_version,
        )


__all__ = ["MeteringService"]
