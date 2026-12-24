"""低基数 Metrics。禁止把 tenant_id / user_id / run_id / trace_id 当作标签。"""

from __future__ import annotations

from opentelemetry import metrics

SAFE_METRIC_LABELS = frozenset(
    {
        "service_name",
        "operation",
        "status",
        "execution_source",
        "tool_name",
        "model_name",
        "strategy",
        "task_type",
    }
)

_HIGH_CARDINALITY = frozenset(
    {
        "tenant_id",
        "tenant.id",
        "user_id",
        "run_id",
        "trace_id",
        "request_id",
        "conversation_id",
        "agent_run_id",
        "span_id",
        "message_id",
    }
)


def get_meter():
    return metrics.get_meter("neorvion")


_HISTOGRAMS: dict[str, object] = {}


def bound_labels(values: dict[str, str] | None) -> dict[str, str]:
    cleaned: dict[str, str] = {}
    for key, value in (values or {}).items():
        lowered = str(key).strip().lower()
        if lowered in _HIGH_CARDINALITY or key not in SAFE_METRIC_LABELS:
            continue
        text = str(value)[:64]
        if text:
            cleaned[key] = text
    return cleaned


def record_duration_ms(name: str, duration_ms: float, labels: dict[str, str] | None = None) -> None:
    """记录耗时直方图。导出失败由 MeterProvider 自行丢弃。"""
    if duration_ms < 0:
        return
    histogram = _HISTOGRAMS.get(name)
    if histogram is None:
        histogram = get_meter().create_histogram(name, unit="ms")
        _HISTOGRAMS[name] = histogram
    histogram.record(float(duration_ms), bound_labels(labels))
