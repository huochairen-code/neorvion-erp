"""记忆提取与冲突处理的内部 Schema。LLM 输出必须经过这里才能进入写入层。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.memory import MemoryStatus, MemoryType

ExtractionOperation = Literal["UPSERT", "UPDATE", "DELETE", "NONE"]
WriteAction = Literal["CREATE", "DEDUP", "SUPERSEDE", "CANDIDATE", "SKIP", "DELETE"]


class ExtractedMemoryCandidate(BaseModel):
    """LLM 结构化提取结果。不得直接当作数据库操作指令。"""

    model_config = ConfigDict(extra="ignore")

    type: MemoryType
    memory_key: str = Field(min_length=1, max_length=96)
    content: str = Field(min_length=1, max_length=500)
    value: dict[str, Any] = Field(default_factory=dict)
    confidence: float = Field(default=0.0, ge=0, le=1)
    explicit: bool = False
    evidence_message_ids: list[int] = Field(default_factory=list, max_length=8)
    operation: ExtractionOperation = "NONE"
    worth_saving: bool = False
    inferred: bool = False
    correction_of_key: str | None = Field(default=None, max_length=96)
    skip_reason: str | None = Field(default=None, max_length=64)

    @field_validator("content")
    @classmethod
    def _strip_content(cls, value: str) -> str:
        return value.strip()

    @field_validator("memory_key")
    @classmethod
    def _strip_key(cls, value: str) -> str:
        return value.strip()


class ExtractionModelOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    memories: list[ExtractedMemoryCandidate] = Field(default_factory=list, max_length=5)
    skip_reason: str | None = Field(default=None, max_length=64)


class NormalizedCandidate(BaseModel):
    """目录规范化后的候选。写入层只接受这个结构。"""

    model_config = ConfigDict(extra="forbid")

    memory_type: MemoryType
    memory_key: str
    content: str
    value: dict[str, Any]
    confidence: float
    explicit: bool
    inferred: bool
    evidence_message_ids: list[int]
    operation: ExtractionOperation
    auto_save: bool


class ExistingMemoryView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    memory_id: int
    memory_key: str
    status: MemoryStatus
    version: int
    content: str
    structured_value: dict[str, Any]
    explicit: bool
    deleted_at: datetime | None = None


class WriteDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: WriteAction
    reason: str
    target_status: MemoryStatus | None = None
    existing_id: int | None = None
    existing_version: int | None = None


class MemoryContextItem(BaseModel):
    """进入 Envelope 的紧凑记忆。不含完整聊天记录，也不是 ERP 证据。"""

    model_config = ConfigDict(extra="forbid")

    memory_id: int
    version: int
    memory_type: str
    memory_key: str
    content: str
    scope: str = "SERVICE_PRIVATE"
    source_service: str = "copilot"
    owner_service: str = "copilot"
