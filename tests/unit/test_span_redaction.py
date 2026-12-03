"""OTel attributes use the same credential rules as event payloads."""

from types import SimpleNamespace

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from aegisloop.domain.redaction import redact_attribute
from aegisloop.observability.telemetry import TRACER_NAME, Telemetry


def _telemetry() -> tuple[Telemetry, InMemorySpanExporter]:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    return Telemetry(tracer=provider.get_tracer(TRACER_NAME)), exporter


def test_redact_attribute_handles_strings_and_sequences() -> None:
    assert redact_attribute("sk-abcdefgh12345678") == "***REDACTED***"
    assert redact_attribute("clean") == "clean"
    assert redact_attribute(["ok", "Bearer abcdefgh12345678"]) == [
        "ok",
        "Bearer ***REDACTED***",
    ]
    assert redact_attribute(7) == 7


def test_step_and_tool_spans_do_not_carry_credentials() -> None:
    telemetry, exporter = _telemetry()
    state = SimpleNamespace(task_id="t-1", tenant_id="tenant-a", trace_id="trace-1")
    identity = SimpleNamespace(tenant_id="tenant-a", trace_id="trace-1")

    with telemetry.step_span(state, 1, "decide sk-abcdefgh12345678"):
        pass
    with telemetry.tool_span(
        identity, task_id="t-1", step_seq=1, name="ghp_abcdefghijklmnopqrstuvwxyz123456"
    ):
        pass

    spans = exporter.get_finished_spans()
    step = next(span for span in spans if span.name == "agent.step")
    tool = next(span for span in spans if span.name == "tool.call")
    assert step.attributes["aegisloop.action"] == "decide ***REDACTED***"
    assert tool.attributes["aegisloop.tool"] == "***REDACTED***"
