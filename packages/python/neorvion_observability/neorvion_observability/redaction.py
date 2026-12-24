"""Span 属性脱敏。默认不采集 Prompt、用户消息、工具结果和 SQL 参数。"""

from __future__ import annotations

import re
from typing import Any

from opentelemetry.sdk.trace import ReadableSpan, SpanProcessor

_SECRET_KEY_FRAGMENTS = (
    "authorization",
    "cookie",
    "set-cookie",
    "password",
    "passwd",
    "secret",
    "api_key",
    "apikey",
    "access_token",
    "refresh_token",
    "id_token",
    "private_key",
    "x-internal-key",
    "x-api-key",
)
_BODY_KEY_FRAGMENTS = (
    "prompt",
    "user_input",
    "user_message",
    "message_content",
    "tool_result",
    "tool_output",
    "db.statement",
    "db.parameters",
    "http.request.body",
    "http.response.body",
)
_TOKEN_RE = re.compile(
    r"(?i)(bearer\s+[a-z0-9._\-]+|sk-[a-z0-9]{8,}|nk_[a-z0-9]{8,}|eyj[a-z0-9_\-]{20,}\.[a-z0-9_\-]{10,})"
)

# 允许出现在 Span 上的业务关联字段。这些是关联键，不是通用 Metrics 标签。
SAFE_ATTRIBUTE_KEYS = frozenset(
    {
        "neorvion.request_id",
        "neorvion.run_id",
        "neorvion.agent_run_id",
        "neorvion.conversation_id",
        "neorvion.execution_source",
        "neorvion.execution_status",
        "neorvion.retry_count",
        "neorvion.agent_name",
        "neorvion.skill_key",
        "neorvion.tool_name",
        "neorvion.model_name",
        "neorvion.error_type",
        "neorvion.sse.first_token_ms",
        "neorvion.origin_otel_trace_id",
        "neorvion.origin_otel_span_id",
        "neorvion.request_type",
        "neorvion.task_type",
        "tenant.id",
        "http.method",
        "http.status_code",
        "http.route",
        "http.target",
        "net.peer.name",
    }
)


def is_sensitive_key(key: str) -> bool:
    lowered = str(key).strip().lower().replace("-", "_")
    if any(fragment in lowered for fragment in _SECRET_KEY_FRAGMENTS):
        return True
    if any(fragment in lowered for fragment in _BODY_KEY_FRAGMENTS):
        return True
    if lowered.endswith("_token") or lowered.endswith("_secret"):
        return True
    return False


def redact_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, bool | int | float):
        return value
    text = str(value)
    return _TOKEN_RE.sub("[REDACTED]", text)


def safe_attributes(values: dict[str, Any] | None) -> dict[str, Any]:
    """过滤敏感键并把剩余值做成 OTel 可接受的标量。"""
    cleaned: dict[str, Any] = {}
    for key, value in (values or {}).items():
        if value is None or is_sensitive_key(str(key)):
            continue
        if isinstance(value, bool | int | float):
            cleaned[str(key)] = value
        else:
            text = redact_value(value)
            if isinstance(text, str) and len(text) > 256:
                text = text[:256] + "…"
            cleaned[str(key)] = text
    return cleaned


class RedactingSpanProcessor(SpanProcessor):
    """导出前删除敏感属性。不改变采样与父子关系。"""

    def on_start(self, span, parent_context=None) -> None:  # noqa: ANN001
        return None

    def on_end(self, span: ReadableSpan) -> None:
        attributes = getattr(span, "_attributes", None)
        if not isinstance(attributes, dict):
            return
        dropped = [key for key in list(attributes) if is_sensitive_key(str(key))]
        for key in dropped:
            attributes.pop(key, None)
        for key, value in list(attributes.items()):
            if isinstance(value, str):
                attributes[key] = redact_value(value)

    def shutdown(self) -> None:
        return None

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        del timeout_millis
        return True
