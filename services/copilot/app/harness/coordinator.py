"""AgentHarness：执行协调入口。

职责：把已验证身份、PreparedExecutionContext 和治理策略收成统一契约，
再交给现有 ChatLiveRun / PersistentChatService / ReplayEvaluationRunner。
不负责意图识别、Skill 匹配、记忆检索、ERP 工具或 LangGraph。
"""

from __future__ import annotations

from typing import Any

from app.core.config import settings
from app.core.tenant import TenantContext
from app.execution.context import PreparedExecutionContext
from app.graph.workflow import AgentRuntime
from app.harness.contracts import (
    ExecutionMode,
    ExecutionPolicy,
    ExecutionRequest,
    ExecutionResult,
    ExecutionSource,
)
from app.harness.events import correlate_event
from app.harness.policy import apply_execution_policy, merge_usage_stats, policy_from
from app.services.quotas import RuntimeGovernance


class AgentHarness:
    """薄协调层。真正的 Graph 执行仍由 PersistentChatService.events 完成。"""

    def request_from_verified(
        self,
        *,
        context: TenantContext,
        request_id: str,
        user_input: str,
        client_request_id: str = "",
        conversation_id: int | None = None,
        task_id: int | None = None,
        skill_mode: str = "AUTO",
        explicit_skill_key: str | None = None,
        source: ExecutionSource = "CHAT",
        mode: ExecutionMode = "PERSISTENT_STREAM",
        parent_run_id: int | None = None,
        evaluation_run_id: int | None = None,
        evaluation_case_key: str | None = None,
        retry_of_message_id: int | None = None,
        claimed_tenant_id: int | None = None,
        claimed_user_id: int | None = None,
    ) -> ExecutionRequest:
        """用已验证身份构造请求。客户端声称的 tenant/user 即使传入也必须被丢弃。

        入参 claimed_* 仅用于测试证明不被采用；生产路径不要把请求体身份传进来。
        """
        del claimed_tenant_id, claimed_user_id, context
        return ExecutionRequest(
            request_id=request_id,
            client_request_id=client_request_id,
            source=source,
            mode=mode,
            conversation_id=conversation_id,
            task_id=task_id,
            user_input=user_input,
            skill_mode=skill_mode or "AUTO",
            explicit_skill_key=explicit_skill_key,
            parent_run_id=parent_run_id,
            evaluation_run_id=evaluation_run_id,
            evaluation_case_key=evaluation_case_key,
            retry_of_message_id=retry_of_message_id,
        )

    def stamp_prepared(
        self,
        prepared: PreparedExecutionContext,
        *,
        request: ExecutionRequest | None = None,
        governance: RuntimeGovernance | None = None,
    ) -> PreparedExecutionContext:
        """给预检契约补上来源和墙钟超时，不改 V18 字段语义。"""
        updates: dict[str, Any] = {}
        if request is not None:
            updates["execution_source"] = request.source
            updates["parent_run_id"] = request.parent_run_id
            if request.task_id is not None and prepared.business_task_id is None:
                updates["business_task_id"] = request.task_id
        if prepared.max_execution_seconds is None and governance is not None and not settings.is_test:
            updates["max_execution_seconds"] = governance.max_execution_seconds
        if not updates:
            return prepared
        return prepared.model_copy(update=updates)

    def bind_runtime(
        self,
        runtime: AgentRuntime,
        *,
        governance: RuntimeGovernance | None,
        prepared: PreparedExecutionContext | None,
        source: ExecutionSource = "CHAT",
    ) -> ExecutionPolicy:
        """后台重建 Runtime 后必须调用：求交白名单并恢复已消耗预算。"""
        policy = policy_from(governance=governance, prepared=prepared, source=source)
        apply_execution_policy(runtime, policy, prepared)
        return policy

    def enrich_sse(
        self,
        event: str,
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
        return correlate_event(
            event,
            data,
            conversation_id=conversation_id,
            message_id=message_id,
            request_id=request_id,
            task_id=task_id,
            parent_run_id=parent_run_id,
            agent_run_id=agent_run_id,
            event_id=event_id,
        )

    def result_from_chat(
        self,
        *,
        status: str,
        runtime: AgentRuntime | None = None,
        message_id: int | None = None,
        agent_run_id: int | None = None,
        task_id: int | None = None,
        output: str | None = None,
        error_code: int | None = None,
        error_message: str | None = None,
        usage: dict[str, Any] | None = None,
        duration_ms: int | None = None,
        evidence_refs: list[str] | None = None,
        trace_id: str | None = None,
        source: ExecutionSource = "CHAT",
        replayed: bool = False,
    ) -> ExecutionResult:
        merged = merge_usage_stats(usage, runtime, source=source) if runtime is not None else usage
        prompt, completion = _token_pair(merged if isinstance(merged, dict) else usage)
        model_calls = None
        tool_calls = None
        if runtime is not None:
            model_calls = int(runtime.model_calls or 0)
            tool_calls = int(runtime.tools.calls) if runtime.tools is not None else None
        elif isinstance(merged, dict):
            model_calls = _optional_int(merged.get("model_calls"))
            tool_calls = _optional_int(merged.get("tool_calls"))
        control = getattr(runtime, "control", None) if runtime is not None else None
        snapshot = control.snapshot() if control is not None else {}
        stop_reason = snapshot.get("stop_reason") if isinstance(snapshot, dict) else None
        return ExecutionResult(
            run_id=message_id,
            agent_run_id=agent_run_id if agent_run_id is not None else _as_int(getattr(runtime, "agent_run_id", None)),
            task_id=task_id,
            status=status,
            output=output,
            evidence_refs=list(evidence_refs or []),
            error_code=error_code,
            error_message=error_message,
            model_calls=model_calls,
            tool_calls=tool_calls,
            prompt_tokens=prompt,
            completion_tokens=completion,
            duration_ms=duration_ms,
            trace_id=trace_id,
            source=source,
            replayed=replayed,
            stop_reason=str(stop_reason) if stop_reason else None,
            graph_steps=_optional_int(snapshot.get("graph_steps")) if isinstance(snapshot, dict) else None,
            retry_attempts=_optional_int(snapshot.get("retry_attempts")) if isinstance(snapshot, dict) else None,
            invoked_runtime=True,
        )

    def wrap_replay_case(
        self,
        *,
        evaluation_run_id: int,
        case_key: str,
        tenant_context: TenantContext,
        user_input: str,
        fixture: dict[str, Any] | None,
        claimed_tenant_id: int | None = None,
        claimed_user_id: int | None = None,
    ) -> tuple[ExecutionRequest, ExecutionResult]:
        """把冻结 Replay Fixture 映射为统一契约。禁止在此调用 Workflow 或写工具。

        fixture 缺失时结果为 SKIPPED，token 保持未知而不是 0。
        """
        request = self.request_from_verified(
            context=tenant_context,
            request_id=f"eval-{evaluation_run_id}-{case_key}",
            user_input=user_input,
            source="EVALUATION_REPLAY",
            mode="REPLAY",
            evaluation_run_id=evaluation_run_id,
            evaluation_case_key=case_key,
            claimed_tenant_id=claimed_tenant_id,
            claimed_user_id=claimed_user_id,
        )
        if not isinstance(fixture, dict):
            result = ExecutionResult(
                status="SKIPPED",
                source="EVALUATION_REPLAY",
                invoked_runtime=False,
                error_code=40493,
                error_message="missing replay fixture",
                trace_id=request.request_id,
            )
            return request, result
        usage = fixture.get("usage") if isinstance(fixture.get("usage"), dict) else {}
        evidence = fixture.get("evidences") if isinstance(fixture.get("evidences"), list) else []
        refs = [
            str(item.get("citation_id"))
            for item in evidence
            if isinstance(item, dict) and item.get("citation_id")
        ]
        tools = fixture.get("tool_calls")
        tool_count = len(tools) if isinstance(tools, list) else None
        completed = bool(fixture.get("agent_completed", True)) and bool(fixture.get("transport_success", True))
        result = ExecutionResult(
            status="SUCCEEDED" if completed else "FAILED",
            output=str(fixture.get("answer") or "") or None,
            evidence_refs=refs,
            model_calls=_optional_int(fixture.get("model_calls")),
            tool_calls=tool_count,
            prompt_tokens=_optional_int(usage.get("input_tokens", usage.get("prompt_tokens"))),
            completion_tokens=_optional_int(usage.get("output_tokens", usage.get("completion_tokens"))),
            duration_ms=_optional_int(fixture.get("latency_ms")),
            trace_id=request.request_id,
            source="EVALUATION_REPLAY",
            invoked_runtime=False,
            stop_reason=str(fixture.get("stop_reason") or "") or None,
            retry_attempts=_optional_int(fixture.get("retry_attempts")),
        )
        return request, result


def _optional_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_int(value: Any) -> int | None:
    return _optional_int(value)


def _token_pair(usage: dict[str, Any] | None) -> tuple[int | None, int | None]:
    if not isinstance(usage, dict):
        return None, None
    prompt = usage.get("prompt_tokens", usage.get("input_tokens"))
    completion = usage.get("completion_tokens", usage.get("output_tokens"))
    return _optional_int(prompt), _optional_int(completion)
