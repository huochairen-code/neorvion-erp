"""V23 执行控制的终止原因与错误码。

对外 SSE 事件名不变；前端和 Trace 通过 error_code + stop_reason 解释为何停止。
用户可见文案保持中文、不带堆栈。
"""

from __future__ import annotations

from typing import Any, Literal

from app.core.exceptions import AppError

StopReason = Literal[
    "BUDGET_EXCEEDED",
    "LOOP_DETECTED",
    "RUN_TIMEOUT",
    "MODEL_TIMEOUT",
    "TOOL_TIMEOUT",
    "RETRY_EXHAUSTED",
    "CIRCUIT_OPEN",
    "CANCELLED",
    "RECOVERY_BLOCKED",
]

# 与现有码兼容：次数/超时/取消沿用 V16/V22；本版只补缺口。
CODE_MODEL_BUDGET = 42978
CODE_TOOL_BUDGET = 42972
CODE_TOOL_ROUNDS = 42973
CODE_SHARED_TOOL_BUDGET = 42979
CODE_GRAPH_STEP_BUDGET = 42974
CODE_DELEGATION_BUDGET = 42975
CODE_RETRY_BUDGET = 42976
CODE_LOOP = 42980
CODE_RETRY_EXHAUSTED = 42983
CODE_CANCELLED = 49900
CODE_RUN_TIMEOUT = 50482
CODE_MODEL_TIMEOUT = 50460
CODE_TOOL_TIMEOUT = 50472
CODE_CIRCUIT_OPEN = 50384
CODE_RECOVERY_BLOCKED = 40986

USER_MESSAGES: dict[str, str] = {
    "BUDGET_EXCEEDED": "本次任务的执行额度已用完，已停止继续调用模型和工具。",
    "LOOP_DETECTED": "检测到重复查询且没有新进展，已停止以免空转。",
    "RUN_TIMEOUT": "任务执行时间已到，已停止。",
    "MODEL_TIMEOUT": "模型响应超时，已停止本次调用。",
    "TOOL_TIMEOUT": "查询下游系统超时，已停止本次工具调用。",
    "RETRY_EXHAUSTED": "临时故障已重试到上限，仍未成功。",
    "CIRCUIT_OPEN": "下游模型服务连续失败，已暂时停止调用以保护系统。",
    "CANCELLED": "任务已取消。",
    "RECOVERY_BLOCKED": "任务无法安全恢复执行，已停止。",
}


def stop_error(
    reason: StopReason,
    *,
    code: int,
    status_code: int,
    message: str | None = None,
    data: dict[str, Any] | None = None,
) -> AppError:
    """构造带 stop_reason 的业务错误，供 Graph / Executor / 恢复路径抛出。"""
    payload = {"stop_reason": reason, **(data or {})}
    return AppError(
        message or USER_MESSAGES[reason],
        code=code,
        status_code=status_code,
        data=payload,
    )


def stop_reason_of(exc: BaseException) -> str | None:
    if isinstance(exc, AppError) and isinstance(exc.data, dict):
        reason = exc.data.get("stop_reason")
        return str(reason) if reason else None
    return None


def reason_for_code(code: int | None) -> str | None:
    mapping = {
        CODE_MODEL_BUDGET: "BUDGET_EXCEEDED",
        CODE_TOOL_BUDGET: "BUDGET_EXCEEDED",
        CODE_TOOL_ROUNDS: "BUDGET_EXCEEDED",
        CODE_SHARED_TOOL_BUDGET: "BUDGET_EXCEEDED",
        CODE_GRAPH_STEP_BUDGET: "BUDGET_EXCEEDED",
        CODE_DELEGATION_BUDGET: "BUDGET_EXCEEDED",
        CODE_RETRY_BUDGET: "BUDGET_EXCEEDED",
        CODE_LOOP: "LOOP_DETECTED",
        CODE_RETRY_EXHAUSTED: "RETRY_EXHAUSTED",
        CODE_CANCELLED: "CANCELLED",
        CODE_RUN_TIMEOUT: "RUN_TIMEOUT",
        CODE_MODEL_TIMEOUT: "MODEL_TIMEOUT",
        50461: "MODEL_TIMEOUT",
        50462: "MODEL_TIMEOUT",
        CODE_TOOL_TIMEOUT: "TOOL_TIMEOUT",
        50470: "TOOL_TIMEOUT",
        50474: "TOOL_TIMEOUT",
        50481: "TOOL_TIMEOUT",
        CODE_CIRCUIT_OPEN: "CIRCUIT_OPEN",
        CODE_RECOVERY_BLOCKED: "RECOVERY_BLOCKED",
    }
    return mapping.get(int(code or 0))
