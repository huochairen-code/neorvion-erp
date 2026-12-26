"""把治理、配额和预检约束收敛成一份可执行策略，并应用到 Runtime。

策略必须在模型调用、工具执行和超时边界生效，不能只停留在配置对象上。
恢复执行时把已消耗次数写回 Runtime，禁止无条件从 0 重新计数。
"""

from __future__ import annotations

from typing import Any

from app.core.config import settings
from app.execution.context import PreparedExecutionContext, apply_constraint_intersection
from app.graph.workflow import AgentRuntime
from app.harness.contracts import ExecutionPolicy, ExecutionSource
from app.services.quotas import RuntimeGovernance

_UNENFORCED = {
    "tenant_monthly_budget": "金额预算由 reserve_chat_quota 在入口预留；Chat Graph 内部不按金额中断",
    "token_cost_hard_limit": "Token/费用仅在 Provider 返回真实 usage 后结算；未知用量不虚构、默认不硬中断",
    "graph_checkpoint_resume": "普通 Chat 无 PostgresSaver，中断后不能从节点续跑",
    "approval_as_run_status": "高风险写操作走 Proposal/审批表，不把 AgentRun 置为 AWAITING_APPROVAL",
    "chat_wall_clock_in_test": "测试环境默认不启用治理墙钟超时，避免 30s 误杀现有单测",
    "circuit_cross_worker": "模型熔断只在当前进程生效，不跨 Worker 共享",
}


def policy_from(
    *,
    governance: RuntimeGovernance | None,
    prepared: PreparedExecutionContext | None,
    source: ExecutionSource = "CHAT",
) -> ExecutionPolicy:
    """合并租户治理与预检快照。求交后只能更严，不能放宽。"""
    notes = dict(_UNENFORCED)
    allowed_tools = list(prepared.allowed_tools) if prepared and prepared.allowed_tools is not None else None
    if governance is not None and governance.allowed_tools is not None:
        gov_tools = set(governance.allowed_tools)
        if allowed_tools is None:
            allowed_tools = sorted(gov_tools)
        else:
            allowed_tools = sorted(set(allowed_tools) & gov_tools)
    max_tools = prepared.max_tool_calls if prepared else None
    if governance is not None:
        max_tools = (
            governance.max_tool_calls
            if max_tools is None
            else min(max_tools, governance.max_tool_calls)
        )
    max_models = prepared.max_model_calls if prepared else None
    configured_models = settings.budget_max_model_calls_per_request
    if configured_models:
        max_models = configured_models if max_models is None else min(max_models, configured_models)
    wall = prepared.max_execution_seconds if prepared else None
    enforce_wall = wall is not None
    if wall is None and governance is not None and not settings.is_test:
        wall = governance.max_execution_seconds
        enforce_wall = True
    if source == "EVALUATION_REPLAY":
        notes["replay_no_tools"] = "Replay 评测读取冻结 Fixture，不调用业务 Tool 或 LangGraph"
    if source in {"EVALUATION_LIVE", "EVALUATION_E2E"}:
        notes["eval_forbid_write"] = "LIVE/E2E 评测强制禁止写工具，不绕过 ToolPolicy 或审批"
        forbid_write = True
    else:
        forbid_write = bool(prepared.forbid_write_tools) if prepared else False
    return ExecutionPolicy(
        allowed_agents=list(prepared.allowed_agents) if prepared and prepared.allowed_agents else None,
        allowed_tools=allowed_tools,
        blocked_tools=list(prepared.blocked_tools) if prepared else [],
        max_model_calls=max_models,
        max_tool_calls=max_tools,
        max_graph_steps=settings.graph_recursion_limit,
        max_retry_attempts=settings.harness_max_retry_attempts,
        max_agent_delegations=settings.multi_agent_max_agents,
        max_execution_seconds=wall,
        forbid_write_tools=forbid_write,
        allow_multi_agent=(
            prepared.allow_multi_agent
            if prepared and prepared.allow_multi_agent is not None
            else (governance.allow_multi_agent if governance is not None else True)
        ),
        consumed_model_calls=int(prepared.consumed_model_calls) if prepared else 0,
        consumed_tool_calls=int(prepared.consumed_tool_calls) if prepared else 0,
        consumed_graph_steps=int(getattr(prepared, "consumed_graph_steps", 0) or 0) if prepared else 0,
        consumed_retry_attempts=int(getattr(prepared, "consumed_retry_attempts", 0) or 0) if prepared else 0,
        consumed_agent_delegations=int(getattr(prepared, "consumed_agent_delegations", 0) or 0)
        if prepared
        else 0,
        wall_clock_enforced=enforce_wall,
        notes=notes,
    )


def apply_execution_policy(
    runtime: AgentRuntime,
    policy: ExecutionPolicy,
    prepared: PreparedExecutionContext | None = None,
) -> None:
    """把策略写入当前 Runtime，并恢复已消耗预算。"""
    if prepared is not None:
        apply_constraint_intersection(runtime, prepared)
    runtime.execution_source = prepared.execution_source if prepared else "CHAT"
    runtime.parent_run_id = prepared.parent_run_id if prepared else None
    if policy.max_model_calls is not None:
        current = runtime.max_model_calls
        runtime.max_model_calls = (
            policy.max_model_calls if current is None else min(current, policy.max_model_calls)
        )
    runtime.model_calls = max(int(runtime.model_calls or 0), policy.consumed_model_calls)
    if policy.wall_clock_enforced:
        runtime.max_execution_seconds = policy.max_execution_seconds
    tools = runtime.tools
    if tools is None:
        _attach_control(runtime, policy)
        return
    if policy.forbid_write_tools:
        tools.forbid_write_tools = True
    if policy.blocked_tools:
        tools.blocked_tools = frozenset(tools.blocked_tools or ()) | frozenset(policy.blocked_tools)
    if policy.allowed_tools is not None:
        snapshot = frozenset(policy.allowed_tools)
        if tools.allowed_tools is None:
            tools.allowed_tools = snapshot
        else:
            tools.allowed_tools = tools.allowed_tools & snapshot
    if policy.max_tool_calls is not None:
        current_limit = tools.max_calls_override
        tools.max_calls_override = (
            policy.max_tool_calls if current_limit is None else min(current_limit, policy.max_tool_calls)
        )
        current_global = tools.global_call_limit
        tools.global_call_limit = (
            tools.max_calls_override
            if current_global is None
            else min(current_global, tools.max_calls_override)
        )
    tools.calls = max(int(tools.calls or 0), policy.consumed_tool_calls)
    if tools.shared_calls is not None:
        tools.shared_calls[0] = max(int(tools.shared_calls[0] or 0), policy.consumed_tool_calls)
    _attach_control(runtime, policy)


def _attach_control(runtime: AgentRuntime, policy: ExecutionPolicy) -> None:
    from app.harness.control import ExecutionControl, attach_control

    existing = getattr(runtime, "control", None)
    if existing is None:
        attach_control(runtime, ExecutionControl.from_policy(policy, cancelled=runtime.disconnected))
        return
    attach_control(runtime, existing)


def restore_execution_from_usage(runtime: AgentRuntime, usage: dict[str, Any] | None) -> None:
    """从 AgentRun.usage 恢复累计预算和循环历史。SSE 重连不得走这条路径清零。"""
    from app.harness.control import ExecutionControl

    control = getattr(runtime, "control", None)
    if not isinstance(control, ExecutionControl):
        return
    control.restore_from_usage(usage)
    runtime.model_calls = max(int(runtime.model_calls or 0), control.budget.consumed.model_calls)
    if runtime.tools is not None:
        runtime.tools.calls = max(int(runtime.tools.calls or 0), control.budget.consumed.tool_calls)
        if runtime.tools.shared_calls is not None:
            runtime.tools.shared_calls[0] = max(
                int(runtime.tools.shared_calls[0] or 0), control.budget.consumed.tool_calls
            )


def tighten_shared_tool_budget(runtime: AgentRuntime) -> None:
    """Multi-Agent 路由时不得把全局工具上限放宽到 settings.tool_max_calls。

    共享计数从当前已消耗次数继续累加，不能在子 Agent 开始时清零。
    """
    tools = runtime.tools
    if tools is None:
        return
    tools.shared_calls = [int(tools.calls or 0)]
    configured = settings.tool_max_calls
    current = tools.global_call_limit
    if current is None:
        tools.global_call_limit = configured
    else:
        tools.global_call_limit = min(int(current), configured)


def merge_usage_stats(
    raw_usage: dict[str, Any] | None,
    runtime: AgentRuntime,
    *,
    source: str = "CHAT",
) -> dict[str, Any] | None:
    """把真实调用次数并入 usage JSON。未知 Token 保持缺省，不写成 0。"""
    from app.harness.control import snapshot_usage

    payload = snapshot_usage(runtime, raw_usage)
    payload["execution_source"] = source
    payload["model_calls"] = max(int(payload.get("model_calls") or 0), int(runtime.model_calls or 0))
    if runtime.tools is not None:
        payload["tool_calls"] = max(int(payload.get("tool_calls") or 0), int(runtime.tools.calls or 0))
    if not payload:
        return None
    return payload
