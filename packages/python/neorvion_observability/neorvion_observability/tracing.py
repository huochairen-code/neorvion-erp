"""Span 辅助函数、业务关联属性与 Worker Trace Link。"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from opentelemetry import context as otel_context
from opentelemetry import trace
from opentelemetry.trace import Link, Span, SpanContext, SpanKind, Status, StatusCode, TraceFlags

from neorvion_observability.redaction import safe_attributes

TRACER_NAME = "neorvion"


def get_tracer():
    return trace.get_tracer(TRACER_NAME)


def current_trace_id() -> str | None:
    """返回当前 OTel Trace ID（32 位 hex）。与业务 request_id / run_id 不是同一个值。"""
    span = trace.get_current_span()
    context = span.get_span_context()
    if context is None or not context.is_valid:
        return None
    return format(context.trace_id, "032x")


def current_span_id() -> str | None:
    span = trace.get_current_span()
    context = span.get_span_context()
    if context is None or not context.is_valid:
        return None
    return format(context.span_id, "016x")


def copy_context():
    """复制当前上下文，供 asyncio.create_task 跨任务延续。"""
    return otel_context.get_current()


def attach_context(ctx) -> Any:
    return otel_context.attach(ctx)


def detach_context(token) -> None:
    try:
        otel_context.detach(token)
    except Exception:
        return


@contextmanager
def use_copied_context(ctx) -> Iterator[None]:
    token = attach_context(ctx)
    try:
        yield
    finally:
        detach_context(token)


def business_attributes(
    *,
    request_id: str | None = None,
    run_id: str | int | None = None,
    agent_run_id: str | int | None = None,
    conversation_id: str | int | None = None,
    tenant_id: int | None = None,
    execution_source: str | None = None,
    execution_status: str | None = None,
    agent_name: str | None = None,
    skill_key: str | None = None,
    tool_name: str | None = None,
    model_name: str | None = None,
    retry_count: int | None = None,
    error_type: str | None = None,
    request_type: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """业务关联字段。可写到 Span，禁止用作通用 Metrics 标签。"""
    values: dict[str, Any] = {}
    if request_id:
        values["neorvion.request_id"] = request_id
    if run_id is not None:
        values["neorvion.run_id"] = str(run_id)
    if agent_run_id is not None:
        values["neorvion.agent_run_id"] = str(agent_run_id)
    if conversation_id is not None:
        values["neorvion.conversation_id"] = str(conversation_id)
    if tenant_id is not None:
        values["tenant.id"] = int(tenant_id)
    if execution_source:
        values["neorvion.execution_source"] = execution_source
    if execution_status:
        values["neorvion.execution_status"] = execution_status
    if agent_name:
        values["neorvion.agent_name"] = agent_name
    if skill_key:
        values["neorvion.skill_key"] = skill_key
    if tool_name:
        values["neorvion.tool_name"] = tool_name
    if model_name:
        values["neorvion.model_name"] = model_name
    if retry_count is not None:
        values["neorvion.retry_count"] = int(retry_count)
    if error_type:
        values["neorvion.error_type"] = error_type
    if request_type:
        values["neorvion.request_type"] = request_type
    if extra:
        values.update(extra)
    return safe_attributes(values)


@contextmanager
def start_span(
    name: str,
    *,
    kind: SpanKind = SpanKind.INTERNAL,
    attributes: dict[str, Any] | None = None,
    links: list[Link] | None = None,
) -> Iterator[Span]:
    """创建子 Span。OTel 未启用时为 NoOp。"""
    with get_tracer().start_as_current_span(
        name,
        kind=kind,
        attributes=safe_attributes(attributes),
        links=links or [],
    ) as span:
        yield span


def set_span_status(span: Span | None, *, error: BaseException | None = None, status: str | None = None) -> None:
    if span is None:
        return
    if error is not None:
        span.record_exception(error)
        span.set_status(Status(StatusCode.ERROR, str(error)[:200]))
        span.set_attribute("neorvion.error_type", type(error).__name__)
        return
    if status and str(status).upper() in {"FAILED", "ERROR", "TIMED_OUT"}:
        span.set_status(Status(StatusCode.ERROR, str(status)))
        return
    span.set_status(Status(StatusCode.OK))


def stamp_origin(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """把当前 OTel ID 写入任务 payload，供 Worker 用 Link 或属性关联。"""
    data = dict(payload or {})
    trace_id = current_trace_id()
    span_id = current_span_id()
    if trace_id:
        data.setdefault("origin_otel_trace_id", trace_id)
    if span_id:
        data.setdefault("origin_otel_span_id", span_id)
    return data


def link_from_ids(trace_id_hex: str | None, span_id_hex: str | None = None) -> list[Link]:
    """用历史 OTel ID 建立 Trace Link。缺 span_id 时只返回空，改用属性关联。"""
    if not trace_id_hex or not span_id_hex:
        return []
    try:
        trace_id = int(trace_id_hex, 16)
        span_id = int(span_id_hex, 16)
    except ValueError:
        return []
    if trace_id == 0 or span_id == 0:
        return []
    context = SpanContext(
        trace_id=trace_id,
        span_id=span_id,
        is_remote=True,
        trace_flags=TraceFlags(TraceFlags.SAMPLED),
    )
    return [Link(context)]


@contextmanager
def start_worker_span(
    name: str,
    *,
    origin_trace_id: str | None = None,
    origin_span_id: str | None = None,
    attributes: dict[str, Any] | None = None,
) -> Iterator[Span]:
    """后台 Worker 开启新 Trace，并通过 Link / 属性关联原始请求。"""
    attrs = dict(attributes or {})
    if origin_trace_id:
        attrs["neorvion.origin_otel_trace_id"] = origin_trace_id
    if origin_span_id:
        attrs["neorvion.origin_otel_span_id"] = origin_span_id
    with start_span(
        name,
        kind=SpanKind.CONSUMER,
        attributes=attrs,
        links=link_from_ids(origin_trace_id, origin_span_id),
    ) as span:
        yield span
