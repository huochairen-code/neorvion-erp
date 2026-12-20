"""统一、可验证的本轮上下文。不是执行契约，也不是 Graph Checkpoint。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.ai.types import ModelMessage
from app.memory.schemas import MemoryContextItem

ENVELOPE_SCHEMA_VERSION = "v18"

ContextStage = Literal["resolver_seed", "execution", "agent_round"]
ContextView = Literal[
    "task_resolver",
    "intent",
    "skill_selector",
    "single_agent",
    "specialist",
    "supervisor",
    "rag_retrieval",
    "rag_generation",
]
RewriteTarget = Literal["knowledge_retrieval", "skipped", "erp_params_not_rewritten"]


class TokenBudgetReport(BaseModel):
    """一次装配或一轮模型调用后的预算拆分。"""

    model_config = ConfigDict(extra="forbid")

    window: int
    system: int = 0
    tools: int = 0
    user: int = 0
    history: int = 0
    summary: int = 0
    tool_results: int = 0
    rag: int = 0
    memory: int = 0
    output_reserve: int = 0
    safety_margin: int = 0
    used: int = 0
    remaining: int = 0
    method: Literal["estimate", "provider"] = "estimate"
    trim_steps: list[str] = Field(default_factory=list)

    def as_public(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class QueryRewriteTrace(BaseModel):
    """知识检索改写轨迹。不得把改写结果当成已校验的 ERP 工具参数。"""

    model_config = ConfigDict(extra="forbid")

    triggered: bool = False
    original_query: str = ""
    rewritten_query: str | None = None
    reason: str = "not_needed"
    source_message_ids: list[int] = Field(default_factory=list)
    model: str | None = None
    latency_ms: int | None = None
    used_query: str = ""
    target: RewriteTarget = "skipped"

    def as_public(self) -> dict[str, Any]:
        return {
            "triggered": self.triggered,
            "reason": self.reason,
            "target": self.target,
            "has_rewrite": bool(self.rewritten_query and self.rewritten_query != self.original_query),
            "used_query": self.used_query[:200],
            "original_query": self.original_query[:200],
            "model": self.model,
            "latency_ms": self.latency_ms,
        }


class ContextSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str
    ref: str
    message_id: int | None = None


class ResolverSeed(BaseModel):
    """第一阶段：给 TaskResolver 的最小输入。禁止在此加载完整执行历史。"""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["v18"] = ENVELOPE_SCHEMA_VERSION
    tenant_id: int
    user_id: int
    conversation_id: int
    current_message: str
    current_message_id: int | None = None
    focus_task_id: int | None = None
    candidates: list[dict[str, Any]] = Field(default_factory=list)
    recent_user_texts: list[str] = Field(default_factory=list)
    auth_scope: list[str] = Field(default_factory=list)
    trace_id: str = ""


class ContextEnvelope(BaseModel):
    """本轮任务相关信息及其来源。

    与 PreparedExecutionContext 的区别：Envelope 描述「模型看到什么」；
    Prepared 描述「后台执行器按什么约束跑」。二者都不得携带 Session、ORM、Token。
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["v18"] = ENVELOPE_SCHEMA_VERSION
    tenant_id: int
    user_id: int
    conversation_id: int
    task_id: int | None = None
    task_version: int | None = None
    task_relation: str | None = None
    task_status: str | None = None
    task_goal: str = ""
    task_type: str = "generic"
    current_message: str
    original_query: str
    current_message_id: int | None = None
    entities: list[dict[str, Any]] = Field(default_factory=list)
    confirmed_params: dict[str, Any] = Field(default_factory=dict)
    missing_params: list[str] = Field(default_factory=list)
    history_messages: list[dict[str, Any]] = Field(default_factory=list)
    loaded_message_ids: list[int] = Field(default_factory=list)
    excluded_message_ids: list[list[int]] = Field(default_factory=list)
    extra_message_ids: list[int] = Field(default_factory=list)
    summary_text: str | None = None
    summary_version: int | None = None
    summary_covered_through: int | None = None
    evidence_refs: list[dict[str, Any]] = Field(default_factory=list)
    sources: list[ContextSource] = Field(default_factory=list)
    auth_scope: list[str] = Field(default_factory=list)
    token: TokenBudgetReport
    rewrite: QueryRewriteTrace = Field(default_factory=QueryRewriteTrace)
    trim_reasons: list[dict[str, Any]] = Field(default_factory=list)
    memories: list[MemoryContextItem] = Field(default_factory=list)
    used_memory_ids: list[int] = Field(default_factory=list)
    used_memory_versions: list[int] = Field(default_factory=list)
    memory_context_tokens: int = 0
    trace_id: str = ""
    stage: ContextStage = "execution"
    view: ContextView | None = None

    def model_messages(self) -> list[ModelMessage]:
        return [item for item in self.history_messages if isinstance(item, dict)]

    def recent_dicts(self, *, limit: int = 8) -> list[dict[str, str]]:
        rows: list[dict[str, str]] = []
        for item in self.history_messages:
            role = str(item.get("role") or "")
            content = str(item.get("content") or "")
            if role in {"user", "assistant"} and content:
                rows.append({"role": role, "content": content})
        return rows[-limit:]

    def public_debug(self) -> dict[str, Any]:
        """给有治理读权限的调试面板。不含 System Prompt、工具原文、凭证。"""
        return {
            "schema_version": self.schema_version,
            "business_task_id": self.task_id,
            "task_version": self.task_version,
            "task_relation": self.task_relation,
            "task_status": self.task_status,
            "task_type": self.task_type,
            "history_message_count": len(self.loaded_message_ids),
            "loaded_message_ids": self.loaded_message_ids[-40:],
            "sources": [item.kind for item in self.sources],
            "summary_used": bool(self.summary_text),
            "summary_version": self.summary_version,
            "query_rewrite": self.rewrite.as_public(),
            "token": self.token.as_public(),
            "trim_reasons": self.trim_reasons,
            "entity_kinds": [str(item.get("kind")) for item in self.entities if item.get("kind")],
            "used_memory_ids": self.used_memory_ids,
            "used_memory_versions": self.used_memory_versions,
            "memory_count": len(self.memories),
            "memory_context_tokens": self.memory_context_tokens,
            "memory_scopes": [item.scope for item in self.memories],
            "memory_source_services": [item.source_service for item in self.memories],
            "stage": self.stage,
        }
