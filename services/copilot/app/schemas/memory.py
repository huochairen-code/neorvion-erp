from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

MemoryTypeOut = Literal[
    "USER_PREFERENCE",
    "USER_PROFILE",
    "BUSINESS_PREFERENCE",
    "WORKFLOW_PREFERENCE",
    "USER_CONSTRAINT",
]
MemoryStatusOut = Literal["CANDIDATE", "ACTIVE", "SUPERSEDED", "DELETED"]


class MemorySourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    conversation_id: int | None
    business_task_id: int | None
    agent_run_id: int | None
    message_id: int | None
    extraction_job_id: int | None
    created_at: datetime
    conversation_accessible: bool = False


class UserMemoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    memory_type: str
    memory_key: str
    content: str
    structured_value: dict[str, Any]
    status: str
    source: str
    explicit: bool
    confidence: float | None
    version: int
    last_confirmed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    sources: list[MemorySourceOut] = Field(default_factory=list)
    scope: str = "SERVICE_PRIVATE"
    source_service: str = "copilot"
    owner_service: str = "copilot"
    allowed_services: list[str] = Field(default_factory=list)


class UserMemoryPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str | None = Field(default=None, min_length=1, max_length=500)
    structured_value: dict[str, Any] | None = None
    scope: Literal["SERVICE_PRIVATE", "USER_SHARED"] | None = None
    allowed_services: list[str] | None = Field(default=None, max_length=8)


class MemoryShareIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_service: str = Field(min_length=2, max_length=32)
    enabled: bool = True


class MemoryGrantOut(BaseModel):
    target_service: str
    status: str
    granted_at: datetime | None = None
    revoked_at: datetime | None = None


class MemorySettingsOut(BaseModel):
    auto_extract_enabled: bool
    cross_service_share_enabled: bool = False
    grants: list[MemoryGrantOut] = Field(default_factory=list)


class MemorySettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    auto_extract_enabled: bool | None = None
    cross_service_share_enabled: bool | None = None


class MemoryExtractionJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    conversation_id: int | None
    user_message_id: int | None
    assistant_message_id: int
    status: str
    skip_reason: str | None
    error_message: str | None
    retry_count: int
    extracted_count: int
    written_count: int
    candidate_count: int
    skipped_count: int
    model_latency_ms: int | None
    prompt_tokens: int | None
    completion_tokens: int | None
    created_at: datetime
    completed_at: datetime | None


class MemoryListOut(BaseModel):
    items: list[UserMemoryOut]
    total: int
    page: int
    page_size: int


class MemoryJobListOut(BaseModel):
    items: list[MemoryExtractionJobOut]
    total: int
    page: int
    page_size: int


class TenantMemoryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    memory_key: str = Field(min_length=1, max_length=96)
    content: str = Field(min_length=1, max_length=500)
    structured_value: dict[str, Any] = Field(default_factory=dict)


class TenantMemoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    memory_type: str
    memory_key: str
    content: str
    structured_value: dict[str, Any]
    status: str
    source_service: str
    version: int
    created_by: int
    updated_by: int
    created_at: datetime
    updated_at: datetime
    scope: str = "TENANT_SHARED"
