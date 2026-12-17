"""统一 Token 预算与确定性降级。保护当前问题、任务目标、实体、权限和必要证据。"""

from __future__ import annotations

from typing import Any

from app.context.envelope import TokenBudgetReport
from app.context.tokenizer import estimate_payload, estimate_tokens
from app.core.config import settings
from app.core.exceptions import AppError

_TOOL_NOTICE = "（工具结果已按预算压缩，完整数据须重新调用工具。）"


def model_window_tokens() -> int:
    """按当前模型提供商给出可用窗口。未知时使用保守配置，不得假装无限。"""
    provider = (settings.model_provider or "").lower()
    model = (settings.chat_model or "").lower()
    if "deepseek" in provider or "deepseek" in model:
        return max(settings.context_window_tokens, settings.conversation_context_tokens)
    if "qwen" in model or "dashscope" in provider:
        return max(settings.context_window_tokens, settings.conversation_context_tokens)
    return settings.context_window_tokens


def build_report(
    *,
    system_prompt: str = "",
    tool_definitions: Any = None,
    user_message: str = "",
    history: list[dict[str, Any]] | None = None,
    summary_text: str | None = None,
    rag_chars: int = 0,
    output_reserve: int | None = None,
) -> TokenBudgetReport:
    window = model_window_tokens()
    output = output_reserve if output_reserve is not None else settings.chat_max_output_tokens
    safety = settings.context_safety_margin_tokens
    system = estimate_tokens(system_prompt)
    tools = estimate_payload(tool_definitions)
    user = estimate_tokens(user_message)
    summary = estimate_tokens(summary_text or "")
    history_tokens = estimate_payload(history or [])
    rag = max(0, (rag_chars + 2) // 3)
    used = system + tools + user + history_tokens + summary + rag
    remaining = window - output - safety - used
    return TokenBudgetReport(
        window=window,
        system=system,
        tools=tools,
        user=user,
        history=history_tokens,
        summary=summary,
        rag=rag,
        output_reserve=output,
        safety_margin=safety,
        used=max(0, used),
        remaining=remaining,
        method="estimate",
    )


def history_budget(report: TokenBudgetReport) -> int:
    """历史+摘要+工具结果可占用的上限。"""
    reserved = report.system + report.tools + report.user + report.output_reserve + report.safety_margin
    return max(256, report.window - reserved)


def split_turns(messages: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    turns: list[list[dict[str, Any]]] = []
    pending: list[dict[str, Any]] = []
    for item in messages:
        if item.get("role") == "user":
            if pending:
                turns.append(pending)
            pending = [item]
        else:
            pending.append(item)
    if pending:
        turns.append(pending)
    return turns


def _compress_tool_content(content: str, limit: int = 400) -> str:
    text = content.strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "\n" + _TOOL_NOTICE


def compress_tool_results(messages: list[dict[str, Any]], *, keep_last: int = 2) -> tuple[list[dict[str, Any]], bool]:
    """压缩较早的 tool 正文，保留成对协议。最近 keep_last 条 tool 尽量原文。"""
    tool_indexes = [index for index, item in enumerate(messages) if item.get("role") == "tool"]
    keep = set(tool_indexes[-keep_last:]) if keep_last else set()
    changed = False
    output: list[dict[str, Any]] = []
    for index, item in enumerate(messages):
        if item.get("role") == "tool" and index not in keep:
            content = str(item.get("content") or "")
            compressed = _compress_tool_content(content)
            if compressed != content:
                changed = True
                output.append({**item, "content": compressed})
                continue
        output.append(item)
    return output, changed


def drop_duplicate_turns(turns: list[list[dict[str, Any]]]) -> tuple[list[list[dict[str, Any]]], bool]:
    seen: set[str] = set()
    kept: list[list[dict[str, Any]]] = []
    changed = False
    for turn in reversed(turns):
        key = str([(item.get("role"), str(item.get("content") or "")[:200]) for item in turn])
        if key in seen and turn and turn[0].get("role") == "user":
            changed = True
            continue
        seen.add(key)
        kept.append(turn)
    kept.reverse()
    return kept, changed


def apply_history_budget(
    messages: list[dict[str, Any]],
    *,
    budget: int,
    summary_text: str | None = None,
    protect_last_user: bool = True,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], TokenBudgetReport]:
    """确定性降级：去重 → 裁旧轮次 → 压缩工具结果 → 用摘要替代更旧原文。

    不会静默丢掉当前用户问题。若保护内容仍超预算，抛出 41390。
    """
    reasons: list[dict[str, Any]] = []
    steps: list[str] = []
    turns = split_turns(messages)
    turns, dropped = drop_duplicate_turns(turns)
    if dropped:
        steps.append("drop_duplicates")
        reasons.append({"step": "drop_duplicates", "detail": "removed_duplicate_turns"})

    def flatten(items: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
        return [message for turn in items for message in turn]

    selected = list(turns)
    used = estimate_payload(flatten(selected)) + estimate_tokens(summary_text or "")
    if used > budget and selected:
        kept: list[list[dict[str, Any]]] = []
        used = estimate_tokens(summary_text or "")
        for turn in reversed(selected):
            size = estimate_payload(turn)
            if kept and used + size > budget:
                reasons.append({"step": "trim_old_turns", "dropped_turns": 1})
                steps.append("trim_old_turns")
                continue
            kept.append(turn)
            used += size
        selected = list(reversed(kept))

    flat = flatten(selected)
    if estimate_payload(flat) + estimate_tokens(summary_text or "") > budget:
        flat, compressed = compress_tool_results(flat)
        if compressed:
            steps.append("compress_tool_results")
            reasons.append({"step": "compress_tool_results"})
        selected = split_turns(flat)

    if estimate_payload(flatten(selected)) + estimate_tokens(summary_text or "") > budget and summary_text:
        keep_recent = max(1, settings.context_summary_keep_recent_turns)
        if len(selected) > keep_recent:
            dropped_count = len(selected) - keep_recent
            selected = selected[-keep_recent:]
            steps.append("replace_old_with_summary")
            reasons.append({"step": "replace_old_with_summary", "dropped_turns": dropped_count})

    flat = flatten(selected)
    if protect_last_user and messages:
        last_user = next((item for item in reversed(messages) if item.get("role") == "user"), None)
        if last_user is not None and not any(
            item.get("role") == "user" and item.get("content") == last_user.get("content") for item in flat
        ):
            flat.append(last_user)

    report = build_report(user_message="", history=flat, summary_text=summary_text)
    report.trim_steps = steps
    report.history = estimate_payload(flat)
    report.used = report.history + report.summary
    report.remaining = budget - report.used
    if report.used > budget and not _has_protected_only(flat):
        raise AppError(
            "当前任务上下文过长，无法在不丢失关键业务信息的前提下继续。请缩小问题范围或开启新任务。",
            code=41390,
            status_code=413,
        )
    if report.used > budget:
        raise AppError(
            "当前用户问题与必要任务信息已超出模型上下文窗口。",
            code=41390,
            status_code=413,
        )
    return flat, reasons, report


def _has_protected_only(messages: list[dict[str, Any]]) -> bool:
    return len(messages) <= 2


def apply_runtime_budget(messages: list[dict[str, Any]], *, system_prompt: str = "") -> tuple[list[dict[str, Any]], list[str]]:
    """Agent 多轮工具调用时压缩不断增长的 messages，不只在 HTTP 预检时裁一次。"""
    if not messages:
        return messages, []
    system = messages[0] if messages[0].get("role") == "system" else None
    body = messages[1:] if system is not None else messages
    report = build_report(system_prompt=system_prompt or str((system or {}).get("content") or ""), history=body)
    budget = history_budget(report)
    if estimate_payload(body) <= budget:
        return messages, []
    trimmed, _reasons, _report = apply_history_budget(body, budget=budget, protect_last_user=True)
    if system is not None:
        return [system, *trimmed], ["runtime_trim"]
    return trimmed, ["runtime_trim"]
