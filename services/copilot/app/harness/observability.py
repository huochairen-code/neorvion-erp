"""V24 可观测性关联。复用现有 AgentRun / TaskRun / ModelCall / ToolRun，不引入 OpenTelemetry。

trace_id 是一次请求的关联键，通常等于 request_id。
run_id 是 Chat SSE 中的助手 message_id。
agent_run_id 是 copilot_agent_runs 主键。
三者不必一一对应：同一 trace 可有多次恢复尝试，一次请求也可派生 Multi-Agent 子任务。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from neorvion_observability import current_trace_id

SERVICE_NAME = "copilot"

# 统计标签禁止使用 run_id / conversation_id / request_id 等高基数标识。
SAFE_METRIC_LABELS = frozenset(
    {
        "service_name",
        "tenant_id",
        "status",
        "stop_reason",
        "execution_source",
        "graph_type",
        "model_name",
        "tool_name",
        "agent_name",
    }
)

HARNESS_STOP_REASONS = frozenset(
    {
        "BUDGET_EXCEEDED",
        "LOOP_DETECTED",
        "RUN_TIMEOUT",
        "MODEL_TIMEOUT",
        "TOOL_TIMEOUT",
        "CANCELLED",
        "UNKNOWN_SIDE_EFFECT",
    }
)

# 权限拒绝不是安全事故。事故需要额外确认。
PERMISSION_DENIED_CODES = frozenset({40372, 40373, 40374, 40378, 40379, 40383})


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def correlation_fields(
    *,
    request_id: str | None = None,
    trace_id: str | None = None,
    run_id: int | None = None,
    agent_run_id: int | None = None,
    parent_run_id: int | None = None,
    parent_span_id: str | None = None,
    span_id: str | None = None,
    task_id: int | None = None,
    conversation_id: int | None = None,
    attempt_id: int | None = None,
    tenant_id: int | None = None,
    actor_id: int | None = None,
    agent_key: str | None = None,
    skill_version: str | None = None,
    policy_version: str | None = None,
    execution_source: str | None = None,
    service_name: str = SERVICE_NAME,
) -> dict[str, Any]:
    """生成可写入 SSE / Trace 的关联字段。已有调用方通过 setdefault 使用，不会覆盖原值。"""
    payload: dict[str, Any] = {"service_name": service_name}
    otel_id = current_trace_id()
    if otel_id:
        payload["otel_trace_id"] = otel_id
    if request_id:
        payload["request_id"] = request_id
        # 业务 trace_id 仍等于 request_id，不得用 OTel trace_id 覆盖。
        payload["trace_id"] = trace_id or request_id
    elif trace_id:
        payload["trace_id"] = trace_id
    if run_id is not None:
        payload["run_id"] = run_id
    if agent_run_id is not None:
        payload["agent_run_id"] = agent_run_id
        payload.setdefault("span_id", span_id or f"agent:{agent_run_id}")
    elif span_id:
        payload["span_id"] = span_id
    if parent_run_id is not None:
        payload["parent_run_id"] = parent_run_id
    if parent_span_id:
        payload["parent_span_id"] = parent_span_id
    if task_id is not None:
        payload["task_id"] = task_id
        payload["business_task_id"] = task_id
    if conversation_id is not None:
        payload["conversation_id"] = conversation_id
    if attempt_id is not None:
        payload["attempt_id"] = attempt_id
    if tenant_id is not None:
        payload["tenant_id"] = tenant_id
    if actor_id is not None:
        payload["actor_id"] = actor_id
    if agent_key:
        payload["agent_key"] = agent_key
    if skill_version:
        payload["skill_version"] = skill_version
    if policy_version:
        payload["policy_version"] = policy_version
    if execution_source:
        payload["execution_source"] = execution_source
    return payload


def make_span(
    *,
    operation_name: str,
    span_id: str,
    trace_id: str | None,
    parent_span_id: str | None = None,
    started_at: datetime | str | None = None,
    ended_at: datetime | str | None = None,
    duration_ms: int | None = None,
    status: str | None = None,
    input_summary: str | None = None,
    output_summary: str | None = None,
    error_type: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """安全的 Span 摘要。不含 Prompt、Token、记忆正文。"""
    start = _iso(started_at)
    end = _iso(ended_at)
    span: dict[str, Any] = {
        "operation_name": operation_name,
        "span_id": span_id,
        "parent_span_id": parent_span_id,
        "trace_id": trace_id,
        "started_at": start,
        "ended_at": end,
        "duration_ms": duration_ms,
        "status": status,
        "input_summary": _clip(input_summary),
        "output_summary": _clip(output_summary),
        "error_type": error_type,
    }
    if extra:
        span["extra"] = extra
    return span


def append_span(usage: dict[str, Any] | None, span: dict[str, Any]) -> dict[str, Any]:
    """把 Span 追加到 AgentRun.usage.spans。心跳合并时必须保留该列表。"""
    payload = dict(usage or {})
    spans = list(payload.get("spans") or [])
    existing = {str(item.get("span_id")) for item in spans if isinstance(item, dict)}
    if span.get("span_id") and str(span["span_id"]) in existing:
        spans = [
            span if isinstance(item, dict) and item.get("span_id") == span.get("span_id") else item
            for item in spans
        ]
    else:
        spans.append(span)
    payload["spans"] = spans[-40:]
    return payload


def merge_usage(existing: dict[str, Any] | None, incoming: dict[str, Any] | None) -> dict[str, Any]:
    """心跳不得覆盖 spans。控制面快照与观测摘要合并。"""
    left = dict(existing or {})
    right = dict(incoming or {})
    spans = list(left.get("spans") or [])
    incoming_spans = right.pop("spans", None)
    left.update(right)
    if incoming_spans:
        by_id = {
            str(item.get("span_id")): item
            for item in spans
            if isinstance(item, dict) and item.get("span_id")
        }
        for item in incoming_spans:
            if not isinstance(item, dict):
                continue
            key = str(item.get("span_id") or "")
            if key:
                by_id[key] = item
            else:
                spans.append(item)
        spans = list(by_id.values()) or spans
    if spans:
        left["spans"] = spans[-40:]
    return left


def safe_usage_view(usage: dict[str, Any] | None) -> dict[str, Any]:
    """给 Trace API 用的 usage 视图，去掉高敏感或无用字段。"""
    if not isinstance(usage, dict):
        return {}
    allowed = {
        "execution_source",
        "stop_reason",
        "model_calls",
        "tool_calls",
        "graph_steps",
        "retry_attempts",
        "agent_delegations",
        "prompt_tokens",
        "completion_tokens",
        "consumed",
        "loop",
        "circuit",
        "spans",
    }
    view = {key: usage[key] for key in allowed if key in usage}
    loop = view.get("loop")
    if isinstance(loop, dict):
        view["loop"] = {
            key: loop.get(key)
            for key in ("repeats", "triggered", "reason", "last_tool")
            if key in loop
        }
    return view


def reconstruct_spans(
    *,
    agent_run: Any,
    tasks: list[Any] | None = None,
    model_calls: list[Any] | None = None,
    tool_runs: list[Any] | None = None,
) -> list[dict[str, Any]]:
    """从已有业务表重建 Span 树。不是独立采集的 OTel Trace。"""
    trace_id = getattr(agent_run, "request_id", None)
    root_id = f"agent:{agent_run.id}"
    usage = agent_run.usage if isinstance(getattr(agent_run, "usage", None), dict) else {}
    spans = [
        make_span(
            operation_name="agent.run",
            span_id=root_id,
            trace_id=trace_id,
            started_at=getattr(agent_run, "started_at", None),
            ended_at=getattr(agent_run, "completed_at", None),
            duration_ms=getattr(agent_run, "total_duration_ms", None),
            status=getattr(agent_run, "status", None),
            input_summary=str(getattr(agent_run, "route_reason", None) or "agent run"),
            output_summary=str(usage.get("stop_reason") or getattr(agent_run, "status", "") or ""),
            error_type=_error_type(getattr(agent_run, "error_code", None), usage.get("stop_reason")),
            extra={
                "graph_type": getattr(agent_run, "graph_type", None),
                "execution_attempt": getattr(agent_run, "execution_attempt", None),
                "execution_source": usage.get("execution_source"),
                "message_id": getattr(agent_run, "message_id", None),
                "conversation_id": getattr(agent_run, "conversation_id", None),
                "business_task_id": getattr(agent_run, "business_task_id", None),
            },
        )
    ]
    for task in tasks or []:
        spans.append(
            make_span(
                operation_name=f"agent.{getattr(task, 'agent_name', 'task')}",
                span_id=f"task:{task.id}",
                parent_span_id=root_id,
                trace_id=trace_id,
                started_at=getattr(task, "started_at", None),
                ended_at=getattr(task, "completed_at", None),
                duration_ms=getattr(task, "duration_ms", None),
                status=getattr(task, "status", None),
                input_summary=getattr(task, "input_summary", None),
                output_summary=getattr(task, "output_summary", None),
                error_type=_error_type(getattr(task, "error_code", None), None),
                extra={"agent_name": getattr(task, "agent_name", None), "task_id": getattr(task, "task_id", None)},
            )
        )
    for call in model_calls or []:
        parent = f"task:{call.agent_task_id}" if getattr(call, "agent_task_id", None) else root_id
        spans.append(
            make_span(
                operation_name="model.call",
                span_id=str(getattr(call, "model_call_id", None) or f"model:{call.id}"),
                parent_span_id=parent,
                trace_id=trace_id,
                started_at=getattr(call, "started_at", None),
                ended_at=getattr(call, "completed_at", None),
                duration_ms=getattr(call, "duration_ms", None),
                status=getattr(call, "status", None),
                input_summary=str(getattr(call, "model_name", None) or "model"),
                output_summary=None,
                error_type=_error_type(getattr(call, "error_code", None), None),
                extra={
                    "model_name": getattr(call, "model_name", None),
                    "model_provider": getattr(call, "model_provider", None),
                    "input_tokens": getattr(call, "input_tokens", None),
                    "output_tokens": getattr(call, "output_tokens", None),
                },
            )
        )
    for tool in tool_runs or []:
        parent = f"task:{tool.agent_task_id}" if getattr(tool, "agent_task_id", None) else root_id
        error_code = getattr(tool, "error_code", None)
        spans.append(
            make_span(
                operation_name=f"tool.{getattr(tool, 'tool_name', 'unknown')}",
                span_id=str(getattr(tool, "tool_call_id", None) or f"tool:{tool.id}"),
                parent_span_id=parent,
                trace_id=trace_id,
                started_at=getattr(tool, "created_at", None),
                ended_at=getattr(tool, "completed_at", None),
                duration_ms=getattr(tool, "duration_ms", None),
                status=getattr(tool, "status", None),
                input_summary=getattr(tool, "input_summary", None),
                output_summary=getattr(tool, "output_summary", None),
                error_type=_error_type(error_code, None),
                extra={
                    "tool_name": getattr(tool, "tool_name", None),
                    "permission_denied": error_code in PERMISSION_DENIED_CODES,
                    "security_incident": False,
                },
            )
        )
    recorded = usage.get("spans") if isinstance(usage.get("spans"), list) else []
    seen = {item["span_id"] for item in spans}
    for item in recorded:
        if not isinstance(item, dict) or item.get("span_id") in seen:
            continue
        spans.append(item)
        seen.add(item.get("span_id"))
    stop_reason = usage.get("stop_reason")
    if stop_reason:
        harness_id = f"harness:{agent_run.id}:{stop_reason}"
        if harness_id not in seen:
            spans.append(
                make_span(
                    operation_name=f"harness.{str(stop_reason).lower()}",
                    span_id=harness_id,
                    parent_span_id=root_id,
                    trace_id=trace_id,
                    started_at=getattr(agent_run, "completed_at", None) or getattr(agent_run, "started_at", None),
                    ended_at=getattr(agent_run, "completed_at", None),
                    duration_ms=0,
                    status="TRIGGERED",
                    input_summary=str(stop_reason),
                    output_summary="Harness 终止原因，不是独立安全事故",
                    error_type=str(stop_reason),
                )
            )
    return spans


def classify_failure(*, status: str | None, error_code: int | None, stop_reason: str | None) -> str:
    """区分拒绝事件、业务失败与安全事故候选。默认不是事故。"""
    if error_code in PERMISSION_DENIED_CODES:
        return "PERMISSION_DENIED"
    if stop_reason in HARNESS_STOP_REASONS:
        return "HARNESS_CONTROL"
    if status in {"CANCELLED"}:
        return "CANCELLED"
    if status in {"FAILED", "TIMED_OUT"}:
        return "BUSINESS_FAILURE"
    return "OK"


def _iso(value: datetime | str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _clip(value: str | None, limit: int = 200) -> str | None:
    if not value:
        return None
    text = str(value).strip()
    return text[:limit]


def _error_type(error_code: int | None, stop_reason: str | None) -> str | None:
    if stop_reason:
        return str(stop_reason)
    if error_code in PERMISSION_DENIED_CODES:
        return "PERMISSION_DENIED"
    if error_code:
        return f"ERR_{error_code}"
    return None
