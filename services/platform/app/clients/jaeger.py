"""查询 Jaeger HTTP API。失败时返回空，不得阻断 Platform 页面。"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from neorvion_observability.redaction import safe_attributes

from app.core.config import settings
from app.core.redaction import redact

logger = logging.getLogger(__name__)


class JaegerClient:
    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None

    def _base(self) -> str:
        return (settings.jaeger_query_url or "").rstrip("/")

    def enabled(self) -> bool:
        return bool(self._base())

    async def get_trace(self, otel_trace_id: str) -> dict[str, Any] | None:
        if not self.enabled() or not otel_trace_id:
            return None
        url = f"{self._base()}/api/traces/{otel_trace_id}"
        try:
            async with httpx.AsyncClient(timeout=settings.jaeger_query_timeout_seconds, trust_env=False) as client:
                response = await client.get(url)
        except httpx.HTTPError:
            logger.warning("jaeger query failed trace_id=%s", otel_trace_id)
            return None
        if response.status_code == 404:
            return None
        if response.status_code >= 400:
            logger.warning("jaeger status=%s trace_id=%s", response.status_code, otel_trace_id)
            return None
        try:
            payload = response.json()
        except ValueError:
            return None
        return payload if isinstance(payload, dict) else None

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None


def parse_jaeger_spans(payload: dict[str, Any] | None) -> list[dict[str, Any]]:
    """把 Jaeger Trace 转成 Platform Span 视图。不含 Prompt 与报文正文。"""
    if not payload:
        return []
    traces = payload.get("data")
    if not isinstance(traces, list) or not traces:
        return []
    trace = traces[0] if isinstance(traces[0], dict) else {}
    processes = trace.get("processes") if isinstance(trace.get("processes"), dict) else {}
    out: list[dict[str, Any]] = []
    for span in trace.get("spans") or []:
        if not isinstance(span, dict):
            continue
        tags = {
            str(item.get("key")): item.get("value")
            for item in span.get("tags") or []
            if isinstance(item, dict) and item.get("key")
        }
        process = processes.get(str(span.get("processID") or ""), {})
        service = process.get("serviceName") if isinstance(process, dict) else None
        start_us = span.get("startTime")
        duration_us = span.get("duration")
        start_ms = int(start_us) / 1000 if isinstance(start_us, int | float) else None
        duration_ms = int(duration_us) / 1000 if isinstance(duration_us, int | float) else None
        error = str(tags.get("error") or tags.get("neorvion.error_type") or "") or None
        out.append(
            {
                "span_id": span.get("spanID"),
                "parent_span_id": _parent_span_id(span),
                "operation_name": span.get("operationName"),
                "event_type": "otel.span",
                "service_name": service,
                "status": "ERROR" if error or tags.get("otel.status_code") == "ERROR" else "OK",
                "error_type": error,
                "error_message": str(tags.get("otel.status_description") or "")[:300] or None,
                "start_time_unix_ms": start_ms,
                "duration_ms": int(duration_ms) if duration_ms is not None else None,
                "model_name": tags.get("neorvion.model_name"),
                "tool_name": tags.get("neorvion.tool_name"),
                "token_usage": tags.get("neorvion.token_usage"),
                "has_io": False,
                "attributes": redact(safe_attributes(tags)),
                "io_preview": {},
            }
        )
    return out


def jaeger_tenant_id(spans: list[dict[str, Any]]) -> int | None:
    for span in spans:
        attrs = span.get("attributes") or {}
        value = attrs.get("tenant.id") or attrs.get("neorvion.tenant_id")
        try:
            if value is not None:
                return int(value)
        except (TypeError, ValueError):
            continue
    return None


def _parent_span_id(span: dict[str, Any]) -> str | None:
    for ref in span.get("references") or []:
        if isinstance(ref, dict) and ref.get("refType") in {"CHILD_OF", "CHILD_OF".lower(), "FOLLOWS_FROM"}:
            return str(ref.get("spanID") or "") or None
    return None


jaeger_client = JaegerClient()
