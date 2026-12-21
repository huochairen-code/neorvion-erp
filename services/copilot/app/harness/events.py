"""把现有 SSE / Trace 事件关联到统一标识，不改对外事件名。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.harness.contracts import ExecutionEvent

# 对外 SSE 事件名保持不变。canonical 只用于日志、评测契约和文档。
SSE_TO_CANONICAL: dict[str, str] = {
    "run_start": "RUN_STARTED",
    "run_status": "RUN_STARTED",
    "model_call_start": "MODEL_STARTED",
    "model_call_end": "MODEL_COMPLETED",
    "model_call_error": "MODEL_COMPLETED",
    "tool_start": "TOOL_STARTED",
    "tool_end": "TOOL_COMPLETED",
    "tool_error": "TOOL_COMPLETED",
    "proposal_created": "APPROVAL_REQUIRED",
    "done": "RUN_COMPLETED",
    "error": "RUN_FAILED",
}

_REDACT_KEYS = frozenset(
    {
        "access_token",
        "token",
        "api_key",
        "authorization",
        "password",
        "secret",
        "memory_text",
        "memory_value",
        "memory_content",
        "content_full",
    }
)


def canonical_name(sse_event: str) -> str:
    return SSE_TO_CANONICAL.get(sse_event, sse_event.upper())


def redact_event_data(data: dict[str, Any]) -> dict[str, Any]:
    """去掉密钥、Token 和记忆正文。业务 ID 可以保留。"""
    cleaned: dict[str, Any] = {}
    for key, value in data.items():
        lowered = str(key).lower()
        if lowered in _REDACT_KEYS or lowered.endswith("_token") or lowered.endswith("_secret"):
            continue
        if isinstance(value, dict):
            cleaned[key] = redact_event_data(value)
        else:
            cleaned[key] = value
    return cleaned


def correlate_event(
    sse_event: str,
    data: dict[str, Any],
    *,
    conversation_id: int | None = None,
    message_id: int | None = None,
    request_id: str | None = None,
    task_id: int | None = None,
    parent_run_id: int | None = None,
    agent_run_id: int | None = None,
    event_id: int | None = None,
) -> dict[str, Any]:
    """给 SSE payload 补关联字段。已有键不被覆盖，事件名保持原样。"""
    payload = redact_event_data(dict(data))
    if request_id:
        payload.setdefault("request_id", request_id)
        payload.setdefault("trace_id", request_id)
    if conversation_id is not None:
        payload.setdefault("conversation_id", conversation_id)
    if message_id is not None:
        payload.setdefault("message_id", message_id)
        payload.setdefault("run_id", message_id)
    if task_id is not None:
        payload.setdefault("task_id", task_id)
        payload.setdefault("business_task_id", task_id)
    if parent_run_id is not None:
        payload.setdefault("parent_run_id", parent_run_id)
    if agent_run_id is not None:
        payload.setdefault("agent_run_id", agent_run_id)
    if event_id is not None:
        payload.setdefault("event_id", event_id)
        payload.setdefault("sequence", event_id)
    return payload


def to_execution_event(
    sse_event: str,
    data: dict[str, Any],
    *,
    conversation_id: int | None = None,
    message_id: int | None = None,
    request_id: str | None = None,
    task_id: int | None = None,
    parent_run_id: int | None = None,
    agent_run_id: int | None = None,
    event_id: int | None = None,
) -> ExecutionEvent:
    payload = correlate_event(
        sse_event,
        data,
        conversation_id=conversation_id,
        message_id=message_id,
        request_id=request_id,
        task_id=task_id,
        parent_run_id=parent_run_id,
        agent_run_id=agent_run_id,
        event_id=event_id,
    )
    return ExecutionEvent(
        canonical=canonical_name(sse_event),
        sse_event=sse_event,
        run_id=payload.get("run_id"),
        agent_run_id=payload.get("agent_run_id"),
        task_id=payload.get("task_id"),
        conversation_id=payload.get("conversation_id"),
        trace_id=payload.get("trace_id") or request_id,
        parent_run_id=payload.get("parent_run_id"),
        event_id=payload.get("event_id"),
        sequence=payload.get("sequence"),
        timestamp=datetime.now(UTC),
        data=payload,
    )
