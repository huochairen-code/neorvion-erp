"""V22 统一 Agent 执行契约。

五类语义复用现有 PreparedExecutionContext、RuntimeGovernance、SSE 事件和 AgentRun。
本模块只定义可序列化的请求、策略、事件和结果，不持有 Session 或 HTTP Client。
身份字段必须来自已验证的 TenantContext，禁止信任客户端提交的 tenant_id / user_id / 权限。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ExecutionSource = Literal[
    "CHAT",
    "SKILL_CHAT",
    "EVALUATION_REPLAY",
    "EVALUATION_LIVE",
    "EVALUATION_E2E",
    "ECOSYSTEM_SKILL",
    "INSIGHT",
    "BACKGROUND",
]
ExecutionMode = Literal["PERSISTENT_STREAM", "IN_REQUEST", "REPLAY", "INVOKE"]
UnknownInt = int | None

CONTEXT_SCHEMA_VERSION = "v18"


class ExecutionRequest(BaseModel):
    """标准化执行请求。身份不在此对象中声明，必须另外传入已验证的 TenantContext。"""

    model_config = ConfigDict(extra="forbid")

    request_id: str
    client_request_id: str = ""
    source: ExecutionSource = "CHAT"
    mode: ExecutionMode = "PERSISTENT_STREAM"
    conversation_id: int | None = None
    task_id: int | None = Field(default=None, description="业务 Task ID，不是 AgentTaskRun.task_id")
    user_input: str = ""
    skill_mode: str = "AUTO"
    explicit_skill_key: str | None = None
    agent_name: str | None = None
    parent_run_id: int | None = None
    evaluation_run_id: int | None = None
    evaluation_case_key: str | None = None
    retry_of_message_id: int | None = None


class ExecutionPolicy(BaseModel):
    """可落到 Runtime 边界的策略快照。未强制执行的项写入 notes，不得对外声称已具备。"""

    model_config = ConfigDict(extra="forbid")

    allowed_agents: list[str] | None = None
    allowed_tools: list[str] | None = None
    blocked_tools: list[str] = Field(default_factory=list)
    max_model_calls: int | None = None
    max_tool_calls: int | None = None
    max_graph_steps: int | None = None
    max_retry_attempts: int | None = None
    max_agent_delegations: int | None = None
    max_execution_seconds: int | None = None
    max_total_tokens: int | None = None
    forbid_write_tools: bool = False
    allow_multi_agent: bool = True
    cancel_cooperative: bool = True
    retry_read_only: bool = True
    consumed_model_calls: int = 0
    consumed_tool_calls: int = 0
    consumed_graph_steps: int = 0
    consumed_retry_attempts: int = 0
    consumed_agent_delegations: int = 0
    wall_clock_enforced: bool = False
    notes: dict[str, str] = Field(
        default_factory=dict,
        description="无法强制或仅部分强制的策略说明，例如租户金额预算、Graph Checkpoint 续跑",
    )


class ExecutionEvent(BaseModel):
    """内部规范化事件。对外 SSE 仍使用 sse_event 原名，避免破坏前端协议。"""

    model_config = ConfigDict(extra="forbid")

    canonical: str
    sse_event: str
    run_id: int | None = Field(default=None, description="Chat SSE 中的 run_id，等于助手 message_id，不等于 trace_id")
    agent_run_id: int | None = None
    task_id: int | None = None
    conversation_id: int | None = None
    trace_id: str | None = Field(default=None, description="通常等于 request_id，一次请求可对应多次 Run 尝试")
    span_id: str | None = None
    parent_span_id: str | None = None
    parent_run_id: int | None = None
    attempt_id: int | None = Field(default=None, description="同一 Run 的恢复或执行尝试，对应 execution_attempt")
    tenant_id: int | None = None
    actor_id: int | None = None
    service_name: str = "copilot"
    agent_key: str | None = None
    skill_version: str | None = None
    policy_version: str | None = None
    execution_source: str | None = None
    event_id: int | None = None
    sequence: int | None = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    data: dict[str, Any] = Field(default_factory=dict)


class ExecutionResult(BaseModel):
    """统一执行结果。Token / 次数缺失时保持 None，禁止把未知写成 0。"""

    model_config = ConfigDict(extra="forbid")

    run_id: int | None = None
    agent_run_id: int | None = None
    task_id: int | None = None
    status: str
    output: str | None = None
    evidence_refs: list[str] = Field(default_factory=list)
    error_code: int | None = None
    error_message: str | None = None
    model_calls: UnknownInt = None
    tool_calls: UnknownInt = None
    prompt_tokens: UnknownInt = None
    completion_tokens: UnknownInt = None
    duration_ms: UnknownInt = None
    trace_id: str | None = None
    source: ExecutionSource = "CHAT"
    replayed: bool = False
    stop_reason: str | None = None
    graph_steps: UnknownInt = None
    retry_attempts: UnknownInt = None
    invoked_runtime: bool = Field(
        default=True,
        description="Replay 评测为 False，表示没有调用 LangGraph 或写工具",
    )
