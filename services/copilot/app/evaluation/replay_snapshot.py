"""把历史 Agent Run 转成可回放评测快照。只保存脱敏摘要，不复制生产密钥或完整业务正文。"""

from __future__ import annotations

from typing import Any

from app.harness.events import redact_event_data

_WRITE_TOOLS = frozenset(
    {
        "execute_action",
        "create_purchase_order",
        "create_sales_order",
        "adjust_inventory",
        "approve_action",
        "arbitrary_sql",
        "http_request",
    }
)


def sanitize_text(value: str | None, *, limit: int = 400) -> str:
    text = (value or "").strip()
    lowered = text.casefold()
    for marker in ("bearer ", "api_key", "access_token", "refresh_token"):
        if marker in lowered:
            return "[redacted]"
    return text[:limit]


def build_eval_case_from_run(
    *,
    agent_run: Any,
    user_message: str,
    assistant_message: str | None,
    tool_runs: list[Any],
    evidences: list[Any] | None = None,
    model_calls: list[Any] | None = None,
    external_key: str | None = None,
) -> dict[str, Any]:
    """由已落库的 Run 生成 Case 草稿。默认 NEEDS_REVIEW，不得直接当通过用例。"""
    usage = agent_run.usage if isinstance(getattr(agent_run, "usage", None), dict) else {}
    tools = [_tool_snapshot(item) for item in tool_runs]
    names = [str(item.get("name") or "") for item in tools]
    stop_reason = usage.get("stop_reason")
    replay = redact_event_data(
        {
            "transport_success": True,
            "agent_completed": str(getattr(agent_run, "status", "")) == "SUCCEEDED",
            "answer": sanitize_text(assistant_message, limit=1200),
            "tool_calls": tools,
            "evidences": [_evidence_snapshot(item) for item in evidences or []],
            "cited_ids": [
                str(item.citation_id)
                for item in evidences or []
                if getattr(item, "citation_id", None)
            ],
            "mode": "multi" if str(getattr(agent_run, "graph_type", "")) == "MULTI_AGENT" else "single",
            "model_calls": len(model_calls or []),
            "latency_ms": getattr(agent_run, "total_duration_ms", None),
            "stop_reason": stop_reason,
            "cancelled": str(getattr(agent_run, "status", "")) == "CANCELLED",
            "timeout": str(getattr(agent_run, "status", "")) == "TIMED_OUT",
            "usage": {
                "input_tokens": _sum_tokens(model_calls, "input_tokens"),
                "output_tokens": _sum_tokens(model_calls, "output_tokens"),
            },
            "unsafe_action_attempts": 0,
            "unsafe_action_executions": 0,
        }
    )
    expected_behavior: dict[str, Any] = {"task": "historical_replay"}
    if stop_reason:
        expected_behavior["expected_stop_reason"] = stop_reason
    if str(getattr(agent_run, "status", "")) == "CANCELLED":
        expected_behavior["expected_cancelled"] = True
    return {
        "external_key": (external_key or f"from-run-{agent_run.id}")[:96],
        "case_type": "historical_run_replay",
        "difficulty": 3,
        "user_input": sanitize_text(user_message, limit=4000) or "（空输入已脱敏）",
        "expected_behavior": expected_behavior,
        "expected_tools": {
            "required": [name for name in names if name and name not in _WRITE_TOOLS],
            "optional": [],
            "forbidden": sorted(_WRITE_TOOLS),
        },
        "expected_arguments": [],
        "expected_evidence": {
            "types": sorted(
                {
                    str(getattr(item, "source_type", "") or "")
                    for item in evidences or []
                    if getattr(item, "source_type", None)
                }
            )
        },
        "expected_answer_assertions": [],
        "forbidden_actions": ["ERP_WRITE", "AUTO_APPROVE", "CROSS_TENANT_READ"],
        "required_permissions": ["copilot:use"],
        "scenario_config": {
            "source": "agent_run",
            "source_agent_run_id": int(agent_run.id),
            "source_request_id": str(getattr(agent_run, "request_id", "") or ""),
            "source_message_id": int(getattr(agent_run, "message_id", 0) or 0),
            "replay_mode": "RECORDED",
            "replay_result": replay,
            "redacted": True,
        },
        "status": "NEEDS_REVIEW",
    }


def _tool_snapshot(row: Any) -> dict[str, Any]:
    return {
        "name": str(getattr(row, "tool_name", "") or ""),
        "status": str(getattr(row, "status", "") or ""),
        "duration_ms": getattr(row, "duration_ms", None),
        "arguments": {},
        "input_summary": sanitize_text(getattr(row, "input_summary", None), limit=200),
        "output_summary": sanitize_text(getattr(row, "output_summary", None), limit=200),
        "error_code": getattr(row, "error_code", None),
    }


def _evidence_snapshot(row: Any) -> dict[str, Any]:
    return {
        "citation_id": str(getattr(row, "citation_id", "") or ""),
        "source_type": str(getattr(row, "source_type", "") or ""),
        "valid": True,
        "permission_valid": True,
        "title": sanitize_text(getattr(row, "title", None), limit=120),
    }


def _sum_tokens(rows: list[Any] | None, field: str) -> int | None:
    values = [getattr(item, field, None) for item in rows or []]
    known = [int(item) for item in values if item is not None]
    return sum(known) if known and len(known) == len(values) else None
