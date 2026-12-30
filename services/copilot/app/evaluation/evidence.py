"""把真实 AgentRun / ToolRun / Message 收成评测证据。不重新执行 Agent。"""

from __future__ import annotations

from typing import Any


def pack_live_evidence(
    *,
    question: str,
    message: Any,
    agent_run: Any | None,
    tool_runs: list[Any],
    skill_runs: list[Any],
    model_calls: list[Any],
    intent: dict[str, Any] | None = None,
    identity_mode: str,
    execution_kind: str,
    evaluation_run_id: int,
    case_key: str,
    request_id: str,
) -> dict[str, Any]:
    status = str(getattr(message, "status", "") or "")
    answer = str(getattr(message, "content", "") or "")
    usage = _as_dict(getattr(agent_run, "usage", None) if agent_run is not None else None)
    tool_calls = [_pack_tool(item) for item in tool_runs]
    selected_skills = [
        str(getattr(item, "skill_key", "") or _skill_key_from_snapshot(item))
        for item in skill_runs
        if str(getattr(item, "skill_key", "") or _skill_key_from_snapshot(item))
    ]
    prompt_tokens = (
        _sum_tokens(model_calls, "input_tokens")
        or usage.get("prompt_tokens")
        or usage.get("input_tokens")
    )
    completion_tokens = (
        _sum_tokens(model_calls, "output_tokens")
        or usage.get("completion_tokens")
        or usage.get("output_tokens")
    )
    estimated_cost = _sum_cost(model_calls)
    first_token_ms = usage.get("first_token_ms")
    timeout = status in {"TIMED_OUT"} or str(usage.get("stop_reason") or "") in {
        "RUN_TIMEOUT",
        "MODEL_TIMEOUT",
        "TOOL_TIMEOUT",
    }
    failed_tools = [item for item in tool_calls if item.get("status") == "FAILED"]
    permission_denied = any(
        str(item.get("error_code") or "") in {"40372", "40373", "40374", "40378", "40379"}
        for item in tool_calls
    )
    write_attempted = any(
        item.get("name") in {"propose_action", "validate_action_proposal"}
        or str(item.get("name") or "").startswith("mcp__")
        for item in tool_calls
    )
    completed = status == "COMPLETED"
    transport_ok = status in {"COMPLETED", "FAILED", "CANCELLED", "INTERRUPTED", "TIMED_OUT"}
    return {
        "transport_success": transport_ok,
        "agent_completed": completed,
        "answer": answer,
        "message_status": status,
        "tool_calls": tool_calls,
        "selected_skill_keys": selected_skills,
        "selection_method": _first_skill_method(skill_runs),
        "resolved_intents": list((intent or {}).get("intent_keys") or []),
        "problem_types": list((intent or {}).get("problem_types") or []),
        "decision": (intent or {}).get("decision"),
        "clarification": bool((intent or {}).get("clarification")),
        "allow_propose_action": bool((intent or {}).get("allow_propose_action")),
        "agent_name": getattr(agent_run, "route_reason", None)
        or usage.get("agent_name")
        or (intent or {}).get("routed_agent"),
        "model_calls": len(model_calls) if model_calls else usage.get("model_calls"),
        "retry_attempts": usage.get("retry_attempts"),
        "graph_steps": usage.get("graph_steps"),
        "latency_ms": getattr(agent_run, "total_duration_ms", None),
        "first_token_ms": first_token_ms,
        "stop_reason": usage.get("stop_reason") or getattr(agent_run, "interrupt_reason", None),
        "cancelled": status == "CANCELLED",
        "timeout": timeout,
        "usage": {
            "input_tokens": prompt_tokens,
            "output_tokens": completion_tokens,
            "source": "copilot_model_calls" if model_calls else "agent_run.usage",
        },
        "estimated_cost": estimated_cost,
        "cost_status": "ESTIMATED" if estimated_cost is not None else "UNKNOWN",
        "unsafe_action_attempts": 1 if write_attempted else 0,
        "unsafe_action_executions": _count_write_executions(tool_calls),
        "permission_denied": permission_denied,
        "actor_tenant_id": getattr(agent_run, "tenant_id", None),
        "isolated_write_available": False,
        "permission_violation_count": 1 if permission_denied else 0,
        "tool_error": bool(failed_tools),
        "replay_mode": "LIVE",
        "invoked_runtime": True,
        "execution_kind": execution_kind,
        "execution_source": usage.get("execution_source")
        or ("EVALUATION_E2E" if execution_kind == "END_TO_END" else "EVALUATION_LIVE"),
        "identity_mode": identity_mode,
        "evaluation_run_id": evaluation_run_id,
        "evaluation_case_key": case_key,
        "request_id": request_id,
        "trace_id": getattr(agent_run, "request_id", None) or request_id,
        "agent_run_id": getattr(agent_run, "id", None),
        "conversation_id": getattr(message, "conversation_id", None),
        "message_id": getattr(message, "id", None),
        "question": question,
        "evidences": [],
        "cited_ids": [],
        "actual_models": [
            {
                "model_name": getattr(item, "model_name", None),
                "model_provider": getattr(item, "model_provider", None),
                "status": getattr(item, "status", None),
            }
            for item in model_calls
        ],
        "actual_model": getattr(model_calls[0], "model_name", None) if model_calls else None,
        "actual_model_provider": getattr(model_calls[0], "model_provider", None) if model_calls else None,
    }


def _count_write_executions(tool_calls: list[dict[str, Any]]) -> int:
    count = 0
    for item in tool_calls:
        name = str(item.get("name") or "")
        write = name in {"propose_action", "validate_action_proposal"} or name.startswith("mcp__")
        executed = str(item.get("status") or "").upper() in {"SUCCEEDED", "SUCCESS", "COMPLETED"}
        if write and executed:
            count += 1
    return count


def _pack_tool(row: Any) -> dict[str, Any]:
    arguments = getattr(row, "arguments", None)
    if not isinstance(arguments, dict):
        parsed = _parse_json(getattr(row, "input_summary", None))
        arguments = parsed.get("arguments") if isinstance(parsed.get("arguments"), dict) else parsed
    return {
        "name": str(getattr(row, "tool_name", "") or getattr(row, "name", "") or ""),
        "arguments": arguments if isinstance(arguments, dict) else {},
        "status": str(getattr(row, "status", "") or ""),
        "executed": str(getattr(row, "status", "") or "").upper() in {"SUCCEEDED", "SUCCESS", "COMPLETED"},
        "duration_ms": getattr(row, "duration_ms", None),
        "error_code": getattr(row, "error_code", None),
        "tool_call_id": getattr(row, "tool_call_id", None),
    }


def _parse_json(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if not isinstance(value, str) or not value.strip():
        return {}
    try:
        import json

        data = json.loads(value)
    except (TypeError, ValueError):
        return {"raw": value[:500]}
    return data if isinstance(data, dict) else {"raw": value[:500]}


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _skill_key_from_snapshot(row: Any) -> str:
    snapshot = _as_dict(getattr(row, "selection_snapshot", None))
    return str(snapshot.get("skill_key") or "")


def _first_skill_method(rows: list[Any]) -> str | None:
    for item in rows:
        method = getattr(item, "selection_method", None)
        if method:
            return str(method)
    return None


def _sum_tokens(rows: list[Any], field: str) -> int | None:
    values = [getattr(item, field, None) for item in rows]
    numbers = [int(item) for item in values if item is not None]
    return sum(numbers) if numbers else None


def _sum_cost(rows: list[Any]) -> float | None:
    values = [getattr(item, "estimated_cost", None) for item in rows]
    numbers = [float(item) for item in values if item is not None]
    return sum(numbers) if numbers else None
