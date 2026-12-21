"""把预算、循环、重试、超时和熔断绑到一次 Run 上。

AgentRuntime.control 与 ToolRuntime.control 必须指向同一实例，
这样并行子 Agent 才能共享父级预算。
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from app.core.config import settings
from app.core.exceptions import AppError
from app.harness.budget import BudgetLimits, ExecutionBudget, budget_from_limits
from app.harness.circuit import CircuitBreaker, breaker_for
from app.harness.contracts import ExecutionPolicy
from app.harness.errors import CODE_CANCELLED, CODE_MODEL_BUDGET, stop_error
from app.harness.loop import LoopDetector, digest_result
from app.harness.retry import RetryPolicy
from app.harness.timeout import cap_timeout, remaining_or_raise


@dataclass(slots=True)
class ExecutionControl:
    """一次 Run 的执行控制器。不持有数据库 Session。"""

    budget: ExecutionBudget
    loop: LoopDetector
    retry: RetryPolicy
    circuit: CircuitBreaker
    cancelled: Callable[[], Awaitable[bool]] | None = None

    @classmethod
    def from_policy(
        cls,
        policy: ExecutionPolicy,
        *,
        cancelled: Callable[[], Awaitable[bool]] | None = None,
        now: datetime | None = None,
        monotonic: float | None = None,
    ) -> ExecutionControl:
        limits = BudgetLimits(
            max_model_calls=policy.max_model_calls,
            max_tool_calls=policy.max_tool_calls,
            max_graph_steps=policy.max_graph_steps,
            max_retry_attempts=policy.max_retry_attempts,
            max_agent_delegations=policy.max_agent_delegations,
            max_execution_seconds=policy.max_execution_seconds if policy.wall_clock_enforced else None,
            max_total_tokens=policy.max_total_tokens,
        )
        budget = budget_from_limits(limits, now=now, monotonic=monotonic if monotonic is not None else time.monotonic())
        budget.consumed.model_calls = max(budget.consumed.model_calls, int(policy.consumed_model_calls or 0))
        budget.consumed.tool_calls = max(budget.consumed.tool_calls, int(policy.consumed_tool_calls or 0))
        budget.consumed.graph_steps = max(budget.consumed.graph_steps, int(policy.consumed_graph_steps or 0))
        budget.consumed.retry_attempts = max(
            budget.consumed.retry_attempts, int(policy.consumed_retry_attempts or 0)
        )
        budget.consumed.agent_delegations = max(
            budget.consumed.agent_delegations, int(policy.consumed_agent_delegations or 0)
        )
        retry = RetryPolicy(max_attempts=int(policy.max_retry_attempts or 0))
        return cls(
            budget=budget,
            loop=LoopDetector(),
            retry=retry,
            circuit=breaker_for(settings.chat_base_url or "llm"),
            cancelled=cancelled,
        )

    async def raise_if_cancelled(self) -> None:
        if self.cancelled is not None and await self.cancelled():
            self.budget.stop_reason = "CANCELLED"
            raise stop_error("CANCELLED", code=CODE_CANCELLED, status_code=499)

    async def before_model(self, *, local_calls: int, local_limit: int | None) -> None:
        """模型调用前：取消、截止时间、熔断、本地限额、共享预算、图步数。"""
        await self.raise_if_cancelled()
        remaining_or_raise(self.budget)
        self.circuit.allow()
        if local_limit is not None and local_calls >= local_limit:
            self.budget.stop_reason = "BUDGET_EXCEEDED"
            raise stop_error(
                "BUDGET_EXCEEDED",
                code=CODE_MODEL_BUDGET,
                status_code=429,
                message="本次任务的模型调用次数已达上限，已停止继续执行。",
                data={"budget_field": "model_calls", "used": local_calls, "limit": local_limit},
            )
        self.budget.consume_graph_step()
        self.budget.consume_model_call()

    def after_model(
        self,
        *,
        settlement_id: str,
        usage: dict[str, Any] | None,
        error: BaseException | None,
    ) -> None:
        if error is None:
            self.circuit.record_success()
        else:
            self.circuit.record_failure(error)
        if not isinstance(usage, dict):
            return
        prompt = usage.get("prompt_tokens", usage.get("input_tokens"))
        completion = usage.get("completion_tokens", usage.get("output_tokens"))
        known = any(value is not None for value in (prompt, completion))
        self.budget.settle_tokens(
            settlement_id,
            prompt_tokens=int(prompt) if prompt is not None else None,
            completion_tokens=int(completion) if completion is not None else None,
            source="PROVIDER" if known else "UNKNOWN",
        )

    async def before_tool(self, tool_name: str, arguments: Any) -> None:
        await self.raise_if_cancelled()
        remaining_or_raise(self.budget)
        verdict = self.loop.preview(tool_name, arguments)
        self.loop.raise_if_triggered(verdict)
        self.budget.consume_graph_step()
        self.budget.consume_tool_call()

    def after_tool(
        self,
        tool_name: str,
        arguments: Any,
        *,
        succeeded: bool,
        result: Any,
        retryable_failure: bool = False,
    ) -> None:
        digest = digest_result(result)
        verdict = self.loop.observe(
            tool_name,
            arguments,
            succeeded=succeeded,
            result_digest=digest,
            retryable_failure=retryable_failure,
        )
        if verdict.triggered:
            self.budget.stop_reason = "LOOP_DETECTED"
            self.loop.raise_if_triggered(verdict)

    async def before_delegation(self, agent_name: str) -> None:
        await self.raise_if_cancelled()
        remaining_or_raise(self.budget)
        self.budget.consume_delegation()
        del agent_name

    def model_timeout(self, configured: float) -> float:
        return cap_timeout(configured, self.budget.remaining_seconds())

    def tool_timeout(self, configured: float) -> float:
        return cap_timeout(configured, self.budget.remaining_seconds())

    def restore_from_usage(self, usage: dict[str, Any] | None) -> None:
        self.budget.restore(usage)
        if isinstance(usage, dict):
            self.loop.restore(usage.get("loop") if isinstance(usage.get("loop"), dict) else None)

    def snapshot(self) -> dict[str, Any]:
        payload = self.budget.snapshot()
        payload["loop"] = self.loop.snapshot()
        payload["circuit"] = self.circuit.snapshot()
        return payload

    async def recover(self, *, cancelled: bool = False) -> None:
        """恢复前复核截止时间和取消。不在此处重跑 Graph。"""
        if cancelled or (self.cancelled is not None and await self.cancelled()):
            self.budget.raise_if_unrecoverable(cancelled=True)
        self.budget.raise_if_unrecoverable(cancelled=False)


def attach_control(runtime: Any, control: ExecutionControl) -> None:
    runtime.control = control
    if runtime.tools is not None:
        runtime.tools.control = control
        if control.cancelled is None:
            control.cancelled = runtime.disconnected


def snapshot_usage(runtime: Any, raw_usage: dict[str, Any] | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = dict(raw_usage) if isinstance(raw_usage, dict) else {}
    control = getattr(runtime, "control", None)
    if isinstance(control, ExecutionControl):
        payload.update(control.snapshot())
    else:
        payload["model_calls"] = int(getattr(runtime, "model_calls", 0) or 0)
        tools = getattr(runtime, "tools", None)
        if tools is not None:
            payload["tool_calls"] = int(getattr(tools, "calls", 0) or 0)
    payload.setdefault("execution_source", getattr(runtime, "execution_source", "CHAT") or "CHAT")
    return payload
