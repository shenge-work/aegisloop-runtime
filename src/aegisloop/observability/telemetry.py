"""Runtime telemetry: task/step spans, counters and latency histograms.

The module never owns an exporter. It reads the globally configured tracer and
meter, so tests can install an in-memory reader and production can add an OTLP
reader without changing call sites. With no provider configured, OpenTelemetry's
proxy objects make every call a cheap no-op.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from time import perf_counter
from typing import Any

from opentelemetry import metrics, trace

from aegisloop.domain.redaction import set_redacted_attribute

TRACER_NAME = "aegisloop.runtime"
_STEP_CONTEXT: ContextVar[Any] = ContextVar("aegisloop_step_span", default=None)
METER_NAME = "aegisloop.runtime"


class Telemetry:
    def __init__(self, *, tracer=None, meter=None) -> None:
        self._tracer = tracer or trace.get_tracer(TRACER_NAME)
        meter = meter or metrics.get_meter(METER_NAME)
        self.events = meter.create_counter(
            "aegisloop.events", unit="1", description="Committed task events by type"
        )
        self.terminal = meter.create_counter(
            "aegisloop.tasks.terminal", unit="1", description="Tasks that reached a terminal status"
        )
        self.model_calls = meter.create_counter(
            "aegisloop.model.calls", unit="1", description="Model invocations"
        )
        self.model_tokens = meter.create_counter(
            "aegisloop.model.tokens", unit="token", description="Tokens consumed by direction"
        )
        self.model_latency = meter.create_histogram(
            "aegisloop.model.latency", unit="ms", description="Model invocation latency"
        )
        self.step_latency = meter.create_histogram(
            "aegisloop.step.latency", unit="ms", description="One agent step (decide + act)"
        )
        self.tool_calls = meter.create_counter(
            "aegisloop.tool.calls", unit="1", description="Tool calls by tool and outcome"
        )
        self.queue_depth = meter.create_gauge(
            "aegisloop.queue.depth",
            unit="1",
            description="Non-terminal tasks by tenant and status",
        )
        self.admission_rejections = meter.create_counter(
            "aegisloop.admission.rejections",
            unit="1",
            description="Task creates rejected because the inflight gate is full",
        )

    @contextmanager
    def task_span(self, attempt) -> Iterator[Any]:
        with self._tracer.start_as_current_span("task.attempt") as span:
            set_redacted_attribute(span, "aegisloop.task_id", attempt.task_id)
            set_redacted_attribute(span, "aegisloop.attempt_id", attempt.id)
            set_redacted_attribute(
                span, "aegisloop.tenant_id", getattr(attempt, "tenant_id", "") or ""
            )
            yield span

    @contextmanager
    def step_span(self, state, step_seq: int, action: str) -> Iterator[Any]:
        with self._tracer.start_as_current_span("agent.step") as span:
            set_redacted_attribute(span, "aegisloop.task_id", state.task_id)
            set_redacted_attribute(span, "aegisloop.tenant_id", state.tenant_id)
            set_redacted_attribute(span, "aegisloop.trace_id", state.trace_id)
            set_redacted_attribute(span, "aegisloop.step_seq", step_seq)
            set_redacted_attribute(span, "aegisloop.action", action)
            _STEP_CONTEXT.set(trace.set_span_in_context(span))
            yield span

    @contextmanager
    def tool_span(self, identity, *, task_id: str, step_seq: int, name: str) -> Iterator[Any]:
        with self._tracer.start_as_current_span("tool.call", context=_STEP_CONTEXT.get()) as span:
            set_redacted_attribute(span, "aegisloop.task_id", task_id)
            set_redacted_attribute(span, "aegisloop.tenant_id", identity.tenant_id)
            set_redacted_attribute(
                span, "aegisloop.trace_id", getattr(identity, "trace_id", "") or ""
            )
            set_redacted_attribute(span, "aegisloop.step_seq", step_seq)
            set_redacted_attribute(span, "aegisloop.tool", name)
            yield span

    def record_event(self, event_type: str) -> None:
        self.events.add(1, {"event_type": event_type})
        if event_type in {"TASK_SUCCEEDED", "TASK_FAILED", "TASK_CANCELED"}:
            self.terminal.add(1, {"status": event_type.removeprefix("TASK_").lower()})

    def record_model(
        self,
        *,
        provider: str,
        usage: dict[str, int],
        latency_ms: float,
        outcome: str = "ok",
    ) -> None:
        self.model_calls.add(1, {"provider": provider, "outcome": outcome})
        self.model_tokens.add(int(usage.get("input_tokens", 0)), {"direction": "input"})
        self.model_tokens.add(int(usage.get("output_tokens", 0)), {"direction": "output"})
        self.model_latency.record(latency_ms, {"provider": provider})

    def record_step(self, *, latency_ms: float, action: str) -> None:
        self.step_latency.record(latency_ms, {"action": action})

    def record_tool(self, *, tool: str, outcome: str, latency_ms: float) -> None:
        self.tool_calls.add(1, {"tool": tool, "outcome": outcome})

    def record_queue_depth(self, *, tenant_id: str, status: str, value: int) -> None:
        self.queue_depth.set(value, {"tenant": tenant_id, "status": status})

    def record_admission_rejection(self) -> None:
        self.admission_rejections.add(1, {"limit": "worker_max_inflight"})


def timed() -> float:
    return perf_counter()


__all__ = ["METER_NAME", "TRACER_NAME", "Telemetry", "timed"]
