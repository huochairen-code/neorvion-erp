"""Neorvion 共享 OpenTelemetry 基础设施。

业务 request_id / run_id 只作为 Span 属性关联，不得转换成 OTel trace_id。
"""

from neorvion_observability.config import ObservabilitySettings, load_settings
from neorvion_observability.metrics import SAFE_METRIC_LABELS, bound_labels, get_meter, record_duration_ms
from neorvion_observability.redaction import safe_attributes
from neorvion_observability.setup import (
    ObservabilityRuntime,
    current_settings,
    is_enabled,
    setup_observability,
    shutdown_observability,
)
from neorvion_observability.tracing import (
    attach_context,
    business_attributes,
    copy_context,
    current_span_id,
    current_trace_id,
    detach_context,
    get_tracer,
    set_span_status,
    stamp_origin,
    start_span,
    start_worker_span,
    use_copied_context,
)

__all__ = [
    "ObservabilityRuntime",
    "ObservabilitySettings",
    "SAFE_METRIC_LABELS",
    "attach_context",
    "bound_labels",
    "business_attributes",
    "copy_context",
    "current_settings",
    "current_span_id",
    "current_trace_id",
    "detach_context",
    "get_meter",
    "get_tracer",
    "is_enabled",
    "load_settings",
    "record_duration_ms",
    "safe_attributes",
    "set_span_status",
    "setup_observability",
    "shutdown_observability",
    "stamp_origin",
    "start_span",
    "start_worker_span",
    "use_copied_context",
]
