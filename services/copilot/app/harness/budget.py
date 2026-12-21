"""统一执行预算：硬限制次数/时间/步数，Token 只做事后结算。

计数在同步方法内完成 check + increment，asyncio 单线程下对并行子 Agent 是原子的。
权威累计写入 AgentRun.usage JSON；进程内存只是当前 Worker 的工作副本。
重复结算 ID 不会再次累加 Token。未知用量保持 None，禁止写成 0。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from app.harness.errors import (
    CODE_DELEGATION_BUDGET,
    CODE_GRAPH_STEP_BUDGET,
    CODE_MODEL_BUDGET,
    CODE_RECOVERY_BLOCKED,
    CODE_RETRY_BUDGET,
    CODE_RUN_TIMEOUT,
    CODE_SHARED_TOOL_BUDGET,
    stop_error,
)


@dataclass(slots=True)
class BudgetLimits:
    max_model_calls: int | None = None
    max_tool_calls: int | None = None
    max_graph_steps: int | None = None
    max_retry_attempts: int | None = None
    max_agent_delegations: int | None = None
    max_execution_seconds: int | None = None
    max_total_tokens: int | None = None
    max_input_tokens: int | None = None
    max_output_tokens: int | None = None
    max_cost: float | None = None


@dataclass(slots=True)
class BudgetConsumed:
    model_calls: int = 0
    tool_calls: int = 0
    graph_steps: int = 0
    retry_attempts: int = 0
    agent_delegations: int = 0
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    tokens_source: str = "UNKNOWN"


@dataclass(slots=True)
class ExecutionBudget:
    """一次 Run 的共享预算。父任务与子 Agent 必须持有同一实例。"""

    limits: BudgetLimits
    consumed: BudgetConsumed = field(default_factory=BudgetConsumed)
    deadline_at: datetime | None = None
    started_at: datetime | None = None
    started_monotonic: float | None = None
    stop_reason: str | None = None
    _settled: set[str] = field(default_factory=set)

    def remaining_seconds(self, now: datetime | None = None) -> float | None:
        """任务剩余墙钟秒数。审批等待不走本对象，避免和模型运行时间混用。"""
        if self.deadline_at is None:
            return None
        current = now or datetime.now(UTC)
        deadline = self.deadline_at
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=UTC)
        if current.tzinfo is None:
            current = current.replace(tzinfo=UTC)
        return (deadline - current).total_seconds()

    def raise_if_deadline(self, now: datetime | None = None) -> None:
        remaining = self.remaining_seconds(now)
        if remaining is not None and remaining <= 0:
            self.stop_reason = "RUN_TIMEOUT"
            raise stop_error("RUN_TIMEOUT", code=CODE_RUN_TIMEOUT, status_code=504)

    def consume_model_call(self) -> int:
        return self._consume("model_calls", self.limits.max_model_calls, CODE_MODEL_BUDGET)

    def consume_tool_call(self) -> int:
        return self._consume("tool_calls", self.limits.max_tool_calls, CODE_SHARED_TOOL_BUDGET)

    def consume_graph_step(self) -> int:
        return self._consume("graph_steps", self.limits.max_graph_steps, CODE_GRAPH_STEP_BUDGET)

    def consume_retry(self) -> int:
        return self._consume("retry_attempts", self.limits.max_retry_attempts, CODE_RETRY_BUDGET)

    def consume_delegation(self) -> int:
        return self._consume(
            "agent_delegations", self.limits.max_agent_delegations, CODE_DELEGATION_BUDGET
        )

    def _consume(self, field: str, limit: int | None, code: int) -> int:
        """同步占用一次额度。失败尝试同样计数，避免重试绕过上限。"""
        self.raise_if_deadline()
        current = int(getattr(self.consumed, field) or 0)
        if limit is not None and current >= int(limit):
            self.stop_reason = "BUDGET_EXCEEDED"
            labels = {
                "model_calls": "模型调用次数",
                "tool_calls": "工具调用次数",
                "graph_steps": "图执行步数",
                "retry_attempts": "重试次数",
                "agent_delegations": "专业 Agent 委派次数",
            }
            raise stop_error(
                "BUDGET_EXCEEDED",
                code=code,
                status_code=429,
                message=f"本次任务的{labels.get(field, field)}已达上限，已停止继续执行。",
                data={"budget_field": field, "used": current, "limit": limit},
            )
        nxt = current + 1
        setattr(self.consumed, field, nxt)
        return nxt

    def settle_tokens(
        self,
        settlement_id: str,
        *,
        prompt_tokens: int | None,
        completion_tokens: int | None,
        source: str = "PROVIDER",
    ) -> None:
        """按结算 ID 幂等累加真实 Token。未知值不写成 0，也不触发硬限制。"""
        if not settlement_id or settlement_id in self._settled:
            return
        self._settled.add(settlement_id)
        if source == "PROVIDER" and (prompt_tokens is not None or completion_tokens is not None):
            self.consumed.tokens_source = "PROVIDER"
        if prompt_tokens is not None:
            self.consumed.prompt_tokens = int(self.consumed.prompt_tokens or 0) + int(prompt_tokens)
        if completion_tokens is not None:
            self.consumed.completion_tokens = int(self.consumed.completion_tokens or 0) + int(
                completion_tokens
            )
        self._maybe_soft_token_stop()

    def _maybe_soft_token_stop(self) -> None:
        """仅在拿到真实 Provider usage 时检查 Token 上限；否则保持软统计。"""
        if self.consumed.tokens_source != "PROVIDER":
            return
        total = int(self.consumed.prompt_tokens or 0) + int(self.consumed.completion_tokens or 0)
        if self.limits.max_total_tokens is not None and total >= self.limits.max_total_tokens:
            self.stop_reason = "BUDGET_EXCEEDED"
            raise stop_error(
                "BUDGET_EXCEEDED",
                code=CODE_MODEL_BUDGET,
                status_code=429,
                message="本次任务的 Token 用量已达上限，已停止继续执行。",
                data={"budget_field": "total_tokens", "used": total, "limit": self.limits.max_total_tokens},
            )

    def snapshot(self) -> dict[str, Any]:
        """写入 AgentRun.usage 的可恢复快照。"""
        return {
            "model_calls": self.consumed.model_calls,
            "tool_calls": self.consumed.tool_calls,
            "graph_steps": self.consumed.graph_steps,
            "retry_attempts": self.consumed.retry_attempts,
            "agent_delegations": self.consumed.agent_delegations,
            "prompt_tokens": self.consumed.prompt_tokens,
            "completion_tokens": self.consumed.completion_tokens,
            "tokens_source": self.consumed.tokens_source,
            "stop_reason": self.stop_reason,
            "deadline_at": self.deadline_at.isoformat() if self.deadline_at else None,
            "run_started_at": self.started_at.isoformat() if self.started_at else None,
            "max_model_calls": self.limits.max_model_calls,
            "max_tool_calls": self.limits.max_tool_calls,
            "max_graph_steps": self.limits.max_graph_steps,
            "max_retry_attempts": self.limits.max_retry_attempts,
            "max_agent_delegations": self.limits.max_agent_delegations,
            "max_execution_seconds": self.limits.max_execution_seconds,
            "settlement_ids": sorted(self._settled),
        }

    def restore(self, usage: dict[str, Any] | None) -> None:
        """从 AgentRun.usage 恢复累计消耗。不得无条件清零。"""
        if not isinstance(usage, dict):
            return
        self.consumed.model_calls = max(self.consumed.model_calls, _as_int(usage.get("model_calls"), 0))
        self.consumed.tool_calls = max(self.consumed.tool_calls, _as_int(usage.get("tool_calls"), 0))
        self.consumed.graph_steps = max(self.consumed.graph_steps, _as_int(usage.get("graph_steps"), 0))
        self.consumed.retry_attempts = max(
            self.consumed.retry_attempts, _as_int(usage.get("retry_attempts"), 0)
        )
        self.consumed.agent_delegations = max(
            self.consumed.agent_delegations, _as_int(usage.get("agent_delegations"), 0)
        )
        prompt = _optional_int(usage.get("prompt_tokens"))
        completion = _optional_int(usage.get("completion_tokens"))
        if prompt is not None:
            self.consumed.prompt_tokens = max(int(self.consumed.prompt_tokens or 0), prompt)
        if completion is not None:
            self.consumed.completion_tokens = max(int(self.consumed.completion_tokens or 0), completion)
        source = usage.get("tokens_source")
        if source in {"PROVIDER", "UNKNOWN", "ESTIMATED"}:
            self.consumed.tokens_source = str(source)
        if usage.get("stop_reason"):
            self.stop_reason = str(usage.get("stop_reason"))
        deadline = _parse_dt(usage.get("deadline_at"))
        if deadline is not None:
            self.deadline_at = deadline
        started = _parse_dt(usage.get("run_started_at"))
        if started is not None:
            self.started_at = started
        ids = usage.get("settlement_ids")
        if isinstance(ids, list):
            self._settled.update(str(item) for item in ids if item)

    def raise_if_unrecoverable(self, *, cancelled: bool = False) -> None:
        """恢复前检查截止时间和取消。普通 Chat 仍不能从 Graph 节点续跑。"""
        if cancelled:
            raise stop_error("CANCELLED", code=49900, status_code=499)
        if self.stop_reason == "CANCELLED":
            raise stop_error("CANCELLED", code=49900, status_code=499)
        remaining = self.remaining_seconds()
        if remaining is not None and remaining <= 0:
            raise stop_error(
                "RECOVERY_BLOCKED",
                code=CODE_RECOVERY_BLOCKED,
                status_code=409,
                message="任务截止时间已过，不能安全恢复执行。",
            )


def budget_from_limits(
    limits: BudgetLimits,
    *,
    now: datetime | None = None,
    monotonic: float | None = None,
) -> ExecutionBudget:
    current = now or datetime.now(UTC)
    deadline = None
    if limits.max_execution_seconds is not None:
        deadline = current + timedelta(seconds=int(limits.max_execution_seconds))
    return ExecutionBudget(
        limits=limits,
        deadline_at=deadline,
        started_at=current,
        started_monotonic=monotonic,
    )


def _as_int(value: Any, default: int) -> int:
    parsed = _optional_int(value)
    return default if parsed is None else parsed


def _optional_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _parse_dt(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
