from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class ConversationCreate(BaseModel):
    title: str = Field(default="新对话", min_length=1, max_length=128, description="会话标题")


class ConversationRename(BaseModel):
    title: str = Field(min_length=1, max_length=128, description="新的会话标题")


class BusinessTaskFocusIn(BaseModel):
    expected_version: int | None = Field(default=None, ge=1)


class ConversationMessageIn(BaseModel):
    client_request_id: str = Field(
        min_length=8, max_length=64, description="客户端生成的幂等请求 ID"
    )
    message: str = Field(min_length=1, max_length=4000, description="本轮用户消息")
    skill_mode: Literal["AUTO", "MANUAL", "NONE"] = Field(
        default="AUTO", description="本轮 Skill 选择模式"
    )
    skill_key: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9-]{2,79}$")
    retry_of_message_id: int | None = Field(
        default=None,
        gt=0,
        description="对已终止的助手消息发起新的执行尝试；不创建新的用户消息",
    )
    business_task_id: int | None = Field(
        default=None,
        gt=0,
        description="显式引用的业务 Task；服务端校验归属",
    )
    reply_to_message_id: int | None = Field(
        default=None,
        gt=0,
        description="回复的历史消息 ID，用于跨任务引用",
    )
    task_action: Literal["new", "continue", "cancel", "update"] | None = Field(
        default=None,
        description="显式任务动作；缺省由服务端判定",
    )
    expected_task_version: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def validate_skill_selection(self) -> "ConversationMessageIn":
        if self.skill_mode == "MANUAL" and not self.skill_key:
            raise ValueError("MANUAL 模式必须提供 skill_key")
        if self.skill_mode != "MANUAL" and self.skill_key is not None:
            raise ValueError("只有 MANUAL 模式可以提供 skill_key")
        return self


class ToolRunOut(BaseModel):
    id: int = Field(description="工具运行记录 ID")
    message_id: int = Field(description="关联的助手消息 ID")
    tool_call_id: str = Field(description="模型生成的本轮工具调用 ID")
    tool_name: str = Field(description="服务端白名单中的工具名称")
    agent_task_id: str | None = Field(default=None, description="关联的专业 Agent 任务标识")
    status: str = Field(description="RUNNING、SUCCEEDED、FAILED 或 CANCELLED")
    duration_ms: int | None
    input_summary: str | None
    output_summary: str | None
    error_code: int | None
    created_at: datetime
    completed_at: datetime | None


class EvidenceOut(BaseModel):
    citation_id: str = Field(description="服务端登记的稳定引用编号，例如 K1 或 E1")
    source_type: str = Field(description="ERP、KNOWLEDGE 或已审核 MCP")
    resource_type: str = Field(description="来源资源类型或只读工具名")
    resource_id: str | None = Field(description="来源资源标识；来源无法精确定位时为空")
    knowledge_base_id: int | None = None
    document_id: int | None = None
    chunk_id: int | None = None
    title: str
    excerpt: str | None = Field(description="经当前权限复核后可展示的历史证据快照")
    source_version: int | None = Field(description="检索时的 Knowledge 文档版本")
    metadata: dict = Field(default_factory=dict, description="页码、标题及检索分数等非敏感元数据")
    observed_at: datetime
    access_status: str = Field(description="ACTIVE、STALE、FORBIDDEN、MISSING 或 UNAVAILABLE")
    source_agent: str | None = Field(default=None, description="产生该证据的专业 Agent")
    agent_task_id: str | None = Field(default=None, description="关联的专业 Agent 任务标识")


class AgentTaskRunOut(BaseModel):
    agent_name: str = Field(description="执行该任务的可信 Agent 名称")
    task_id: str = Field(description="父运行内稳定的任务标识")
    status: str = Field(description="任务当前状态或终态")
    duration_ms: int | None = Field(description="已完成任务耗时，单位毫秒")
    model_calls: int = Field(description="任务实际模型调用次数")
    tool_calls: int = Field(description="任务实际工具调用次数")
    evidence_count: int = Field(description="任务登记的有效证据数")
    error_code: int | None = Field(description="任务失败时的脱敏业务错误码")


class AgentRunOut(BaseModel):
    id: int = Field(description="Multi-Agent 父运行 ID")
    graph_type: str = Field(description="本轮实际执行的图类型")
    status: str = Field(description="父运行当前状态或终态")
    route_reason: str | None = Field(description="服务端 Router 的脱敏路由原因")
    total_duration_ms: int | None = Field(description="父运行端到端耗时，单位毫秒")
    tasks: list[AgentTaskRunOut] = Field(
        default_factory=list, description="该父运行下的 Agent 子任务"
    )
    event_seq: int = Field(default=0, description="该 Run 已发布事件的最大序号，用于 SSE 增量订阅")
    interrupt_reason: str | None = Field(default=None, description="中断或取消请求原因，不含敏感细节")
    request_id: str | None = Field(default=None, description="与 Trace / SSE 关联的 request_id")
    business_task_id: int | None = Field(default=None, description="本轮业务 Task")
    model_calls: int | None = Field(default=None, description="真实模型调用次数；未知为 null")
    tool_calls: int | None = Field(default=None, description="真实工具调用次数；未知为 null")
    graph_steps: int | None = Field(default=None, description="已执行 Graph 步数")
    retry_attempts: int | None = Field(default=None, description="已消耗的额外重试次数")
    agent_delegations: int | None = Field(default=None, description="已委派专业 Agent 次数")
    max_model_calls: int | None = Field(default=None, description="本轮模型调用上限")
    max_tool_calls: int | None = Field(default=None, description="本轮工具调用上限")
    prompt_tokens: int | None = Field(default=None, description="真实输入 Token；未知为 null")
    completion_tokens: int | None = Field(default=None, description="真实输出 Token；未知为 null")
    tokens_source: str | None = Field(default=None, description="PROVIDER / UNKNOWN / ESTIMATED")
    stop_reason: str | None = Field(default=None, description="BUDGET_EXCEEDED 等终止原因")
    loop_kind: str | None = Field(default=None, description="循环类型，如 identical_tool")
    deadline_at: str | None = Field(default=None, description="任务墙钟截止时间")
    error_code: int | None = Field(default=None, description="策略终止或失败错误码")
    execution_source: str | None = Field(default=None, description="CHAT / SKILL_CHAT 等来源")


class SkillRunSummaryOut(BaseModel):
    id: int = Field(description="关联的 SkillRun ID")
    skill_id: int
    skill_key: str
    skill_name: str
    skill_version: int
    status: str
    selection_method: str | None = None
    selection_reason: str | None = None
    plan_id: int | None = None
    plan_step_key: str | None = None
    loaded_resources: list[str] = Field(default_factory=list)
    safe_error: str | None = None


class MessageOut(BaseModel):
    id: int = Field(description="消息 ID")
    role: str = Field(description="面向用户的 user 或 assistant 角色")
    content: str
    status: str = Field(description="本轮生成状态")
    request_id: str = Field(description="服务端生成的稳定运行 ID")
    retry_of_message_id: int | None = Field(default=None, description="重新执行关联的原助手消息 ID")
    business_task_id: int | None = Field(default=None, description="所属业务 Task；历史消息可为空")
    created_at: datetime
    updated_at: datetime
    tool_runs: list[ToolRunOut] = Field(default_factory=list)
    evidences: list[EvidenceOut] = Field(default_factory=list)
    agent_runs: list[AgentRunOut] = Field(default_factory=list)
    skill_runs: list[SkillRunSummaryOut] = Field(default_factory=list)
    intent_status: dict | None = Field(default=None, description="该轮意图识别摘要")
    last_event_seq: int = Field(
        default=0,
        description="服务端已产生的事件水位，不是客户端已应用游标",
    )
    snapshot_event_seq: int = Field(
        default=0,
        description="已写入 PostgreSQL 的答案前缀对应的事件序号；F5 后应使用该值作为 after",
    )
    live: bool = Field(default=False, description="当前进程或租约证明执行者仍存活")
    interrupt_reason: str | None = Field(default=None, description="中断原因或 cancel_requested")
    can_retry: bool = Field(
        default=False,
        description="是否允许从该轮用户消息发起新的执行尝试；已成功的写工具默认不允许",
    )
    retry_denied_reason: str | None = Field(
        default=None,
        description="不允许重试时的用户可读原因；允许重试时为空",
    )
    can_reconnect: bool = Field(
        default=False,
        description="是否允许订阅原 Agent Run，不创建新消息",
    )
    can_cancel: bool = Field(default=False, description="是否允许请求取消仍在 RUNNING 的任务")
    debug_execution: bool = Field(default=False, description="服务端开发调试模式，前端仅用于提示")
    context_debug: dict | None = Field(
        default=None,
        description="上下文来源调试信息；仅治理读权限可见，不含 System Prompt 或工具原文",
    )
    feedback: dict | None = Field(
        default=None,
        description="当前用户对本条助手回答的反馈；未反馈时为空",
    )


class ConversationOut(BaseModel):
    id: int
    title: str
    status: str
    created_at: datetime
    updated_at: datetime
    active_task_id: int | None = Field(default=None, description="当前焦点业务 Task")


class BusinessTaskOut(BaseModel):
    id: int
    status: str
    goal: str
    task_type: str
    version: int
    missing_params: list[str] = Field(default_factory=list)
    confirmed_params: dict = Field(default_factory=dict)
    entity_refs: list[dict] = Field(default_factory=list)
    expires_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ConversationDetailOut(ConversationOut):
    messages: list[MessageOut]
    tasks: list[BusinessTaskOut] = Field(default_factory=list)
    active_task: BusinessTaskOut | None = None


class ConversationListOut(BaseModel):
    items: list[ConversationOut]
    total: int
    page: int
    page_size: int
