"""Telemetry: spans, counters and histograms land in the in-memory readers."""

from types import SimpleNamespace

from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from aegisloop.observability.telemetry import METER_NAME, TRACER_NAME, Telemetry


def _telemetry() -> tuple[Telemetry, InMemorySpanExporter, InMemoryMetricReader]:
    exporter = InMemorySpanExporter()
    tracer_provider = TracerProvider()
    tracer_provider.add_span_processor(SimpleSpanProcessor(exporter))
    reader = InMemoryMetricReader()
    meter_provider = MeterProvider(metric_readers=[reader])
    telemetry = Telemetry(
        tracer=tracer_provider.get_tracer(TRACER_NAME),
        meter=meter_provider.get_meter(METER_NAME),
    )
    return telemetry, exporter, reader


def _metric_points(reader: InMemoryMetricReader):
    data = reader.get_metrics_data()
    points = []
    if data is None:
        return points
    for resource in data.resource_metrics:
        for scope in resource.scope_metrics:
            for metric in scope.metrics:
                for point in metric.data.data_points:
                    value = getattr(point, "value", None)
                    if value is None:
                        value = getattr(point, "sum", 0)
                    points.append((metric.name, dict(point.attributes), value))
    return points


def test_task_step_and_tool_spans_share_the_step_parent() -> None:
    telemetry, exporter, _reader = _telemetry()
    attempt = SimpleNamespace(task_id="t-1", id="a-1", tenant_id="tenant-a")
    state = SimpleNamespace(task_id="t-1", tenant_id="tenant-a", trace_id="trace-1")
    identity = SimpleNamespace(tenant_id="tenant-a", trace_id="trace-1")

    with telemetry.task_span(attempt) as task_span:
        with telemetry.step_span(state, 1, "decide"):
            pass
        with telemetry.tool_span(identity, task_id="t-1", step_seq=1, name="runtime.echo"):
            pass

    spans = exporter.get_finished_spans()
    names = [span.name for span in spans]
    assert names == ["agent.step", "tool.call", "task.attempt"]
    step, tool, task = spans
    assert step.parent is not None and step.parent.span_id == task.context.span_id
    assert tool.parent is not None and tool.parent.span_id == step.context.span_id
    assert step.attributes["aegisloop.trace_id"] == "trace-1"
    assert tool.attributes["aegisloop.tool"] == "runtime.echo"
    assert task_span is not None


def test_counters_and_histograms_carry_tenant_free_attributes() -> None:
    telemetry, _exporter, reader = _telemetry()

    telemetry.record_event("MODEL_RESULT_COMMITTED")
    telemetry.record_event("TASK_SUCCEEDED")
    telemetry.record_model(
        provider="fake", usage={"input_tokens": 10, "output_tokens": 4}, latency_ms=12.5
    )
    telemetry.record_step(latency_ms=20.0, action="final")
    telemetry.record_tool(tool="runtime.echo", outcome="ok", latency_ms=3.0)
    reader.force_flush()

    points = _metric_points(reader)
    names = {name for name, _attrs, _value in points}
    assert names == {
        "aegisloop.events",
        "aegisloop.tasks.terminal",
        "aegisloop.model.calls",
        "aegisloop.model.tokens",
        "aegisloop.model.latency",
        "aegisloop.step.latency",
        "aegisloop.tool.calls",
    }
    terminal = [p for p in points if p[0] == "aegisloop.tasks.terminal"][0]
    assert terminal[1] == {"status": "succeeded"} and terminal[2] == 1
    tokens = {
        (attrs["direction"], value)
        for name, attrs, value in points
        if name == "aegisloop.model.tokens"
    }
    assert tokens == {("input", 10), ("output", 4)}
    tool = [p for p in points if p[0] == "aegisloop.tool.calls"][0]
    assert tool[1] == {"tool": "runtime.echo", "outcome": "ok"}
