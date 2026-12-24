from opentelemetry.sdk.trace.export import SpanExportResult

from neorvion_observability.config import load_settings
from neorvion_observability.setup import FailOpenSpanExporter


class _BoomExporter:
    def export(self, spans):  # noqa: ANN001
        raise ConnectionError("collector down")

    def shutdown(self) -> None:
        raise RuntimeError("shutdown failed")

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        raise TimeoutError("flush timeout")


def test_fail_open_exporter_never_raises() -> None:
    exporter = FailOpenSpanExporter(_BoomExporter())
    assert exporter.export([]) == SpanExportResult.SUCCESS
    exporter.shutdown()
    assert exporter.force_flush() is False


def test_disabled_by_default(monkeypatch) -> None:
    monkeypatch.delenv("NEORVION_OTEL_ENABLED", raising=False)
    settings = load_settings(service_name="copilot")
    assert settings.enabled is False
    assert settings.service_name == "copilot"
