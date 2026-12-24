from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult

from neorvion_observability import tracing
from neorvion_observability.tracing import (
    business_attributes,
    current_trace_id,
    stamp_origin,
    start_span,
    start_worker_span,
)


class InMemorySpanExporter(SpanExporter):
    def __init__(self) -> None:
        self._spans: list = []

    def export(self, spans):  # noqa: ANN001
        self._spans.extend(spans)
        return SpanExportResult.SUCCESS

    def get_finished_spans(self):
        return list(self._spans)


def _bind_tracer(monkeypatch) -> InMemorySpanExporter:
    """当前 SDK 不允许覆盖全局 TracerProvider，测试只替换本包 get_tracer。"""
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(tracing, "get_tracer", lambda: provider.get_tracer("neorvion"))
    return exporter


def test_business_attributes_do_not_invent_otel_ids() -> None:
    attrs = business_attributes(request_id="req-1", run_id=42, tenant_id=7)
    assert attrs["neorvion.request_id"] == "req-1"
    assert attrs["neorvion.run_id"] == "42"
    assert attrs["tenant.id"] == 7
    assert "trace_id" not in attrs


def test_start_span_records_child_and_trace_id_is_not_run_id(monkeypatch) -> None:
    exporter = _bind_tracer(monkeypatch)
    with start_span("copilot.agent.run", attributes={"neorvion.run_id": "99"}):
        otel_id = current_trace_id()
        with start_span("copilot.llm", attributes={"neorvion.model_name": "demo"}):
            child_id = current_trace_id()
    spans = exporter.get_finished_spans()
    names = {item.name for item in spans}
    assert names == {"copilot.agent.run", "copilot.llm"}
    assert otel_id == child_id
    assert otel_id != "99"
    assert len(otel_id or "") == 32


def test_worker_span_keeps_origin_attribute(monkeypatch) -> None:
    exporter = _bind_tracer(monkeypatch)
    origin = "a" * 32
    with start_worker_span("knowledge.doc.parse", origin_trace_id=origin):
        pass
    spans = exporter.get_finished_spans()
    assert spans[0].attributes["neorvion.origin_otel_trace_id"] == origin


def test_stamp_origin_copies_current_ids_without_overwriting(monkeypatch) -> None:
    _bind_tracer(monkeypatch)
    with start_span("knowledge.doc.enqueue"):
        payload = stamp_origin({"document_id": 3, "origin_otel_trace_id": "keep"})
    assert payload["document_id"] == 3
    assert payload["origin_otel_trace_id"] == "keep"
    with start_span("knowledge.doc.enqueue"):
        stamped = stamp_origin({"document_id": 4})
    assert len(stamped["origin_otel_trace_id"]) == 32
    assert stamped["origin_otel_trace_id"] != "4"
