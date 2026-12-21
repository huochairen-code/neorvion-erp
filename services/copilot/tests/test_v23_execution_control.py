"""V23 Harness 执行控制：预算、循环、超时、重试、恢复、取消、熔断。"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import httpx
import pytest
from app.ai.types import ChatDelta, ModelToolCall
from app.core.exceptions import AppError
from app.core.permissions import PermissionCode
from app.erp.client import ErpApiClient
from app.graph.workflow import AgentRuntime, CopilotWorkflow
from app.harness.budget import BudgetLimits, ExecutionBudget, budget_from_limits
from app.harness.circuit import CircuitBreaker, reset_breakers
from app.harness.contracts import ExecutionPolicy
from app.harness.control import ExecutionControl, attach_control
from app.harness.errors import (
    CODE_CIRCUIT_OPEN,
    CODE_LOOP,
    CODE_MODEL_BUDGET,
    CODE_RECOVERY_BLOCKED,
    CODE_RETRY_EXHAUSTED,
    CODE_SHARED_TOOL_BUDGET,
)
from app.harness.loop import LoopDetector
from app.harness.lifecycle import can_resume_graph
from app.harness.policy import apply_execution_policy, policy_from, restore_execution_from_usage
from app.harness.retry import RetryPolicy, is_write_tool
from app.tools.executor import ToolExecutor, ToolRuntime
from app.tools.registry import build_tool_registry

from conftest import make_context


def _runtime(**kwargs) -> AgentRuntime:
    tools = ToolRuntime(
        tenant=make_context(extra_permissions={PermissionCode.ORDER_READ.value, PermissionCode.INVENTORY_READ.value}),
        access_token="user-token",
        erp_audience_authorized=True,
        allowed_tools=frozenset({"list_sales_orders", "get_inventory"}),
    )
    return AgentRuntime(tools=tools, **kwargs)


def _control(*, max_model_calls: int = 12, max_tool_calls: int = 8, max_retry: int = 2) -> ExecutionControl:
    policy = ExecutionPolicy(
        max_model_calls=max_model_calls,
        max_tool_calls=max_tool_calls,
        max_graph_steps=16,
        max_retry_attempts=max_retry,
        max_agent_delegations=4,
        wall_clock_enforced=False,
    )
    control = ExecutionControl.from_policy(policy)
    control.retry = RetryPolicy(max_attempts=max_retry, base_delay_seconds=0, jitter=0)
    return control


def _erp(handler) -> ErpApiClient:
    return ErpApiClient(
        base_url="https://erp.test",
        connect_timeout=1,
        read_timeout=1,
        transport=httpx.MockTransport(handler),
    )


class RepeatToolAdapter:
    async def stream(self, *_args, **_kwargs) -> AsyncIterator[ChatDelta]:
        yield ChatDelta(
            finished=True,
            tool_calls=(
                ModelToolCall(
                    id="loop-1",
                    name="list_sales_orders",
                    arguments='{"sort_by":"total_amount","sort_order":"desc","page":1}',
                ),
            ),
        )


class AnswerAdapter:
    async def stream(self, *_args, **_kwargs) -> AsyncIterator[ChatDelta]:
        yield ChatDelta(text="最大订单是 SO1 [E1]。")
        yield ChatDelta(finished=True, usage={"prompt_tokens": 10, "completion_tokens": 4})


class FlakyAdapter:
    def __init__(self) -> None:
        self.calls = 0

    async def stream(self, *_args, **_kwargs) -> AsyncIterator[ChatDelta]:
        self.calls += 1
        if self.calls < 3:
            raise AppError("模型服务暂时不可用（HTTP 500）", code=50260, status_code=502)
        yield ChatDelta(text="已恢复。")
        yield ChatDelta(finished=True, usage={"prompt_tokens": 8, "completion_tokens": 3})


def _sales_payload() -> dict:
    return {
        "code": 0,
        "data": {
            "items": [{"id": 1, "order_no": "SO1", "total_amount": 100, "currency_code": "CNY"}],
            "total": 1,
            "page": 1,
            "page_size": 1,
            "has_more": False,
            "sort_by": "total_amount",
            "sort_order": "desc",
        },
    }


@pytest.mark.asyncio
async def test_normal_run_checks_budget_and_saves_real_usage() -> None:
    runtime = _runtime()
    attach_control(runtime, _control(max_model_calls=4, max_tool_calls=4, max_retry=0))
    workflow = CopilotWorkflow(AnswerAdapter(), executor=None)
    events = []
    async for event in workflow.stream([{"role": "user", "content": "最大订单？"}], context=runtime):
        events.append(event)
    assert runtime.model_calls == 1
    assert runtime.control.budget.consumed.model_calls == 1
    assert runtime.control.budget.consumed.prompt_tokens == 10
    assert runtime.control.budget.consumed.tokens_source == "PROVIDER"
    assert any(item.get("event") == "done" for item in events)


@pytest.mark.asyncio
async def test_executor_detects_identical_tool_loop() -> None:
    calls = {"n": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, json=_sales_payload())

    runtime = _runtime()
    attach_control(runtime, _control(max_tool_calls=8, max_retry=0))
    executor = ToolExecutor(build_tool_registry(), _erp(handler))
    call = ModelToolCall(
        id="loop-1",
        name="list_sales_orders",
        arguments='{"sort_by":"total_amount","sort_order":"desc","page":1}',
    )
    await executor.execute(call, runtime.tools)
    await executor.execute(call, runtime.tools)
    with pytest.raises(AppError) as exc:
        await executor.execute(call, runtime.tools)
    assert exc.value.code == CODE_LOOP
    assert calls["n"] == 2


@pytest.mark.asyncio
async def test_identical_tool_loop_is_stopped() -> None:
    calls = {"n": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, json=_sales_payload())

    runtime = _runtime()
    attach_control(runtime, _control(max_model_calls=8, max_tool_calls=8, max_retry=0))
    workflow = CopilotWorkflow(
        RepeatToolAdapter(),
        executor=ToolExecutor(build_tool_registry(), _erp(handler)),
    )
    with pytest.raises(AppError) as exc:
        async for _event in workflow.stream(
            [{"role": "user", "content": "查询金额最大的销售订单"}],
            context=runtime,
        ):
            pass
    assert exc.value.code == CODE_LOOP
    assert exc.value.data["stop_reason"] == "LOOP_DETECTED"
    assert calls["n"] == 2


def test_pagination_and_noise_keys_are_not_loops() -> None:
    detector = LoopDetector()
    first = detector.observe("list_sales_orders", {"page": 1, "request_id": "a"}, succeeded=True, result_digest="p1")
    second = detector.observe("list_sales_orders", {"page": 2, "request_id": "b"}, succeeded=True, result_digest="p2")
    assert not first.triggered
    assert not second.triggered
    same = detector.preview(
        "list_sales_orders",
        {"sort_by": "total_amount", "request_id": "x", "timestamp": "now"},
    )
    detector.observe(
        "list_sales_orders",
        {"sort_by": "total_amount", "request_id": "1"},
        succeeded=True,
        result_digest="same",
    )
    detector.observe(
        "list_sales_orders",
        {"sort_by": "total_amount", "request_id": "2"},
        succeeded=True,
        result_digest="same",
    )
    blocked = detector.preview("list_sales_orders", {"sort_by": "total_amount", "request_id": "3"})
    assert blocked.triggered
    assert same.fingerprint
    assert "request_id" not in (same.fingerprint or "")


@pytest.mark.asyncio
async def test_transient_failure_retries_and_consumes_retry_budget() -> None:
    adapter = FlakyAdapter()
    runtime = _runtime()
    attach_control(runtime, _control(max_model_calls=6, max_retry=2))
    workflow = CopilotWorkflow(adapter, executor=None)
    async for event in workflow.stream([{"role": "user", "content": "hi"}], context=runtime):
        if event.get("event") == "done":
            assert "已恢复" in str(event["data"]["answer"])
    assert adapter.calls == 3
    assert runtime.control.budget.consumed.retry_attempts == 2
    assert runtime.control.budget.consumed.model_calls == 3


@pytest.mark.asyncio
async def test_model_budget_stops_further_calls() -> None:
    runtime = _runtime(max_model_calls=0)
    attach_control(runtime, _control(max_model_calls=0, max_retry=0))
    workflow = CopilotWorkflow(AnswerAdapter(), executor=None)
    with pytest.raises(AppError) as exc:
        async for _event in workflow.stream([{"role": "user", "content": "hi"}], context=runtime):
            pass
    assert exc.value.code == CODE_MODEL_BUDGET
    assert exc.value.data["stop_reason"] == "BUDGET_EXCEEDED"


@pytest.mark.asyncio
async def test_tool_timeout_is_classified_and_can_exhaust_retry() -> None:
    def timeout(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout")

    runtime = _runtime()
    attach_control(runtime, _control(max_tool_calls=8, max_retry=2))
    executor = ToolExecutor(build_tool_registry(), _erp(timeout))
    with pytest.raises(AppError) as exc:
        await executor.execute(
            ModelToolCall(id="t1", name="list_sales_orders", arguments='{"page":1}'),
            runtime.tools,
        )
    assert exc.value.code == CODE_RETRY_EXHAUSTED
    assert runtime.control.budget.consumed.retry_attempts == 2
    assert runtime.control.budget.consumed.tool_calls == 1


@pytest.mark.asyncio
async def test_restart_restore_does_not_reset_budget_or_loop() -> None:
    runtime = _runtime()
    policy = policy_from(governance=None, prepared=None)
    apply_execution_policy(runtime, policy)
    runtime.control.budget.consume_model_call()
    runtime.control.budget.consume_tool_call()
    runtime.control.loop.observe("list_sales_orders", {"page": 1}, succeeded=True, result_digest="a")
    snapshot = runtime.control.snapshot()
    rebuilt = _runtime()
    apply_execution_policy(rebuilt, policy)
    restore_execution_from_usage(rebuilt, snapshot)
    assert rebuilt.control.budget.consumed.model_calls == 1
    assert rebuilt.control.budget.consumed.tool_calls == 1
    assert rebuilt.control.loop.fingerprints
    assert can_resume_graph() is False
    rebuilt.control.budget.deadline_at = datetime.now(UTC) - timedelta(seconds=1)
    with pytest.raises(AppError) as exc:
        await rebuilt.control.recover()
    assert exc.value.code == CODE_RECOVERY_BLOCKED


@pytest.mark.asyncio
async def test_cancel_stops_next_model_and_tool_scheduling() -> None:
    cancelled = {"on": False}

    async def disconnected() -> bool:
        return cancelled["on"]

    runtime = _runtime(disconnected=disconnected)
    attach_control(runtime, _control(max_retry=0))
    runtime.control.cancelled = disconnected
    cancelled["on"] = True
    workflow = CopilotWorkflow(AnswerAdapter(), executor=None)
    with pytest.raises(AppError) as exc:
        async for _event in workflow.stream([{"role": "user", "content": "hi"}], context=runtime):
            pass
    assert exc.value.code == 49900
    assert exc.value.data["stop_reason"] == "CANCELLED"


@pytest.mark.asyncio
async def test_multi_agent_shared_model_budget_is_atomic() -> None:
    budget = budget_from_limits(BudgetLimits(max_model_calls=1))
    won: list[int] = []
    lost: list[int] = []

    async def worker() -> None:
        try:
            budget.consume_model_call()
            won.append(1)
        except AppError as exc:
            lost.append(exc.code)

    await asyncio.gather(worker(), worker(), worker())
    assert won == [1]
    assert lost == [CODE_MODEL_BUDGET, CODE_MODEL_BUDGET]


@pytest.mark.asyncio
async def test_write_timeout_is_not_retried() -> None:
    attempts = {"n": 0}

    async def factory():
        attempts["n"] += 1
        raise AppError("工具执行超时", code=50472, status_code=504)

    policy = RetryPolicy(max_attempts=2, base_delay_seconds=0, jitter=0)
    with pytest.raises(AppError) as exc:
        await policy.run(factory, write_unsafe=True)
    assert attempts["n"] == 1
    assert exc.value.code == 50472
    assert is_write_tool("propose_action")
    assert is_write_tool("mcp__demo")
    assert not is_write_tool("list_sales_orders")


def test_circuit_ignores_permission_errors_and_opens_on_downstream_failures() -> None:
    reset_breakers()
    breaker = CircuitBreaker(name="llm-test", failure_threshold=3, cooldown_seconds=30, clock=lambda: 100.0)
    breaker.record_failure(AppError("无权", code=40372, status_code=403))
    assert breaker.state == "CLOSED"
    fail = AppError("模型服务暂时不可用", code=50260, status_code=502)
    breaker.record_failure(fail)
    breaker.record_failure(fail)
    breaker.record_failure(fail)
    assert breaker.state == "OPEN"
    with pytest.raises(AppError) as exc:
        breaker.allow()
    assert exc.value.code == CODE_CIRCUIT_OPEN


def test_policy_applies_default_model_limit_to_ordinary_chat() -> None:
    policy = policy_from(governance=None, prepared=None)
    assert policy.max_model_calls == 12
    runtime = _runtime()
    apply_execution_policy(runtime, policy)
    assert runtime.max_model_calls == 12
    assert runtime.control is not None
    assert runtime.tools.control is runtime.control


def test_unknown_tokens_are_not_invented_on_settle() -> None:
    budget = ExecutionBudget(limits=BudgetLimits(max_model_calls=4))
    budget.settle_tokens("call-1", prompt_tokens=None, completion_tokens=None, source="UNKNOWN")
    assert budget.consumed.prompt_tokens is None
    budget.settle_tokens("call-1", prompt_tokens=9, completion_tokens=3, source="PROVIDER")
    assert budget.consumed.prompt_tokens is None
    budget.settle_tokens("call-2", prompt_tokens=9, completion_tokens=3, source="PROVIDER")
    assert budget.consumed.prompt_tokens == 9


@pytest.mark.asyncio
async def test_local_tool_limit_still_enforced_without_double_count_on_preview() -> None:
    runtime = ToolRuntime(
        tenant=make_context(extra_permissions={PermissionCode.ORDER_READ.value}),
        access_token="user-token",
        erp_audience_authorized=True,
        max_calls_override=1,
        calls=1,
    )
    with pytest.raises(AppError) as exc:
        await ToolExecutor(build_tool_registry(), AsyncMock()).execute(
            ModelToolCall(id="1", name="list_sales_orders", arguments="{}"),
            runtime,
        )
    assert exc.value.code == 42972


def test_shared_tool_budget_code_is_used_for_parent_limit() -> None:
    budget = budget_from_limits(BudgetLimits(max_tool_calls=0))
    with pytest.raises(AppError) as exc:
        budget.consume_tool_call()
    assert exc.value.code == CODE_SHARED_TOOL_BUDGET
