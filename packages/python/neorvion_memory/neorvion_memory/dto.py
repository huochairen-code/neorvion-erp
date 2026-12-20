"""跨服务 Memory API 的请求/响应 DTO。不依赖 Copilot ORM。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

MemoryScope = Literal["SERVICE_PRIVATE", "USER_SHARED", "TENANT_SHARED", "GLOBAL"]


class MemoryQueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_type: str | None = Field(default=None, max_length=64)
    scene: str | None = Field(default=None, max_length=64)
    memory_keys: list[str] = Field(default_factory=list, max_length=32)
    memory_types: list[str] = Field(default_factory=list, max_length=8)
    limit: int = Field(default=8, ge=1, le=20)
    token_budget: int = Field(default=400, ge=32, le=2000)
    request_id: str | None = Field(default=None, max_length=64)


class MemoryItem(BaseModel):
    """运行时可用的 ACTIVE 记忆。不含聊天原文、提取任务或凭据。"""

    model_config = ConfigDict(extra="ignore")

    memory_id: int
    memory_key: str
    memory_type: str
    content: str
    structured_value: dict[str, Any] = Field(default_factory=dict)
    scope: str
    source_service: str
    owner_service: str = ""
    version: int


class MemoryQueryResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    items: list[MemoryItem] = Field(default_factory=list)
    used_tokens: int = 0
    degraded: bool = False
    degrade_reason: str | None = None


class MemoryCandidateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    memory_key: str = Field(min_length=1, max_length=96)
    content: str = Field(min_length=1, max_length=500)
    structured_value: dict[str, Any] = Field(default_factory=dict)
    source_event_id: str | None = Field(default=None, max_length=96)
    request_id: str = Field(min_length=8, max_length=64)


class MemoryCandidateResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    memory_id: int | None = None
    memory_key: str | None = None
    status: str = "CANDIDATE"
    version: int | None = None
    idempotent: bool = False
    skipped: bool = False
    skip_reason: str | None = None
