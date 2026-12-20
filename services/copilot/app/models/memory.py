"""V20 用户长期记忆；V21 补充作用域、来源服务与共享授权。

隔离边界仍是 tenant_id + user_id。TENANT_SHARED 使用独立表，禁止 user_id=0。
GLOBAL 作用域不开放。不替代 V17 任务短期记忆或 V18 Envelope。
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import TenantMixin, TimestampMixin


class MemoryType(StrEnum):
    USER_PREFERENCE = "USER_PREFERENCE"
    USER_PROFILE = "USER_PROFILE"
    BUSINESS_PREFERENCE = "BUSINESS_PREFERENCE"
    WORKFLOW_PREFERENCE = "WORKFLOW_PREFERENCE"
    USER_CONSTRAINT = "USER_CONSTRAINT"


class MemoryStatus(StrEnum):
    CANDIDATE = "CANDIDATE"
    ACTIVE = "ACTIVE"
    SUPERSEDED = "SUPERSEDED"
    DELETED = "DELETED"


class MemorySourceKind(StrEnum):
    EXTRACTION = "EXTRACTION"
    USER = "USER"
    SYSTEM = "SYSTEM"


class MemoryJobStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    CANCELLED = "CANCELLED"


class MemoryRevisionOp(StrEnum):
    CREATE = "CREATE"
    UPSERT = "UPSERT"
    SUPERSEDE = "SUPERSEDE"
    DELETE = "DELETE"
    CONFIRM = "CONFIRM"
    REJECT = "REJECT"
    RESTORE = "RESTORE"
    PATCH = "PATCH"
    DEDUP = "DEDUP"
    SHARE = "SHARE"
    UNSHARE = "UNSHARE"
    SCOPE = "SCOPE"


class MemoryScope(StrEnum):
    SERVICE_PRIVATE = "SERVICE_PRIVATE"
    USER_SHARED = "USER_SHARED"
    TENANT_SHARED = "TENANT_SHARED"
    GLOBAL = "GLOBAL"


class ShareGrantStatus(StrEnum):
    ACTIVE = "ACTIVE"
    REVOKED = "REVOKED"


class UserMemorySetting(TimestampMixin, TenantMixin, Base):
    """每个租户用户一份记忆偏好。关闭自动提取或共享都不会删除已有记忆。"""

    __tablename__ = "copilot_user_memory_settings"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_copilot_user_memory_settings_tenant_id"),
        UniqueConstraint("tenant_id", "user_id", name="uq_copilot_user_memory_settings_owner"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    auto_extract_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    # 跨服务共享总开关。关闭后其他服务不能再读 USER_SHARED，不影响 Copilot 私有记忆。
    cross_service_share_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )


class UserMemory(TimestampMixin, TenantMixin, Base):
    """跨会话长期记忆。唯一约束包含作用域与服务命名空间，避免跨服务互相覆盖。"""

    __tablename__ = "copilot_user_memories"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_copilot_user_memories_tenant_id"),
        CheckConstraint(
            "memory_type IN ("
            "'USER_PREFERENCE','USER_PROFILE','BUSINESS_PREFERENCE',"
            "'WORKFLOW_PREFERENCE','USER_CONSTRAINT')",
            name="ck_copilot_user_memories_type",
        ),
        CheckConstraint(
            "status IN ('CANDIDATE','ACTIVE','SUPERSEDED','DELETED')",
            name="ck_copilot_user_memories_status",
        ),
        CheckConstraint(
            "source IN ('EXTRACTION','USER','SYSTEM')",
            name="ck_copilot_user_memories_source",
        ),
        CheckConstraint(
            "scope IN ('SERVICE_PRIVATE','USER_SHARED')",
            name="ck_copilot_user_memories_scope",
        ),
        CheckConstraint(
            "(scope = 'SERVICE_PRIVATE' AND owner_service <> '') OR "
            "(scope = 'USER_SHARED' AND owner_service = '')",
            name="ck_copilot_user_memories_owner_ns",
        ),
        CheckConstraint("version >= 1", name="ck_copilot_user_memories_version"),
        CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="ck_copilot_user_memories_confidence",
        ),
        Index(
            "ix_copilot_user_memories_owner_key",
            "tenant_id",
            "user_id",
            "memory_key",
            "status",
        ),
        Index(
            "ix_copilot_user_memories_owner_status",
            "tenant_id",
            "user_id",
            "status",
            "updated_at",
        ),
        Index(
            "uq_copilot_user_memories_active_ns",
            "tenant_id",
            "user_id",
            "memory_key",
            "scope",
            "owner_service",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
        Index(
            "uq_copilot_user_memories_candidate_ns",
            "tenant_id",
            "user_id",
            "memory_key",
            "scope",
            "owner_service",
            unique=True,
            postgresql_where=text("status = 'CANDIDATE'"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    memory_type: Mapped[str] = mapped_column(String(32), nullable=False)
    memory_key: Mapped[str] = mapped_column(String(96), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    structured_value: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="CANDIDATE")
    source: Mapped[str] = mapped_column(String(16), nullable=False, server_default="EXTRACTION")
    explicit: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    confidence: Mapped[float | None] = mapped_column(Float)
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    supersedes_id: Mapped[int | None] = mapped_column(BigInteger)
    last_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # SERVICE_PRIVATE / USER_SHARED。GLOBAL 与 TENANT_SHARED 不写本表。
    scope: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default="SERVICE_PRIVATE"
    )
    # 记忆最初来自哪个服务。不等于当前允许谁读取。
    source_service: Mapped[str] = mapped_column(String(32), nullable=False, server_default="copilot")
    # SERVICE_PRIVATE 归属于哪个服务；USER_SHARED 必须为空字符串。
    owner_service: Mapped[str] = mapped_column(String(32), nullable=False, server_default="copilot")
    # USER_SHARED 允许使用的服务白名单。空数组表示沿用用户级授权 ∩ 目录。
    allowed_services: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )


class MemoryExtractionJob(TimestampMixin, TenantMixin, Base):
    """一轮已完成对话的后台记忆提取任务。PostgreSQL 是权威状态，Redis 只调度。"""

    __tablename__ = "copilot_memory_extraction_jobs"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_copilot_memory_extraction_jobs_tenant_id"),
        UniqueConstraint(
            "tenant_id",
            "assistant_message_id",
            name="uq_copilot_memory_extraction_jobs_assistant",
        ),
        CheckConstraint(
            "status IN ('PENDING','RUNNING','SUCCEEDED','FAILED','SKIPPED','CANCELLED')",
            name="ck_copilot_memory_extraction_jobs_status",
        ),
        CheckConstraint("retry_count >= 0", name="ck_copilot_memory_extraction_jobs_retry"),
        CheckConstraint("max_attempts >= 1", name="ck_copilot_memory_extraction_jobs_attempts"),
        ForeignKeyConstraint(
            ["tenant_id", "user_id", "conversation_id"],
            [
                "copilot_conversations.tenant_id",
                "copilot_conversations.user_id",
                "copilot_conversations.id",
            ],
            ondelete="SET NULL",
            name="fk_copilot_memory_extraction_jobs_conversation",
        ),
        Index(
            "ix_copilot_memory_extraction_jobs_recover",
            "status",
            "lease_until",
            "created_at",
        ),
        Index(
            "ix_copilot_memory_extraction_jobs_owner",
            "tenant_id",
            "user_id",
            "created_at",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    conversation_id: Mapped[int | None] = mapped_column(BigInteger)
    user_message_id: Mapped[int | None] = mapped_column(BigInteger)
    assistant_message_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    agent_run_id: Mapped[int | None] = mapped_column(BigInteger)
    business_task_id: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="PENDING")
    skip_reason: Mapped[str | None] = mapped_column(String(64))
    error_code: Mapped[int | None] = mapped_column()
    error_message: Mapped[str | None] = mapped_column(String(500))
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="3")
    extracted_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    written_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    candidate_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    skipped_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    model_latency_ms: Mapped[int | None] = mapped_column()
    prompt_tokens: Mapped[int | None] = mapped_column()
    completion_tokens: Mapped[int | None] = mapped_column()
    model_name: Mapped[str | None] = mapped_column(String(64))
    lease_owner: Mapped[str | None] = mapped_column(String(96))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MemorySource(TenantMixin, Base):
    """一条长期记忆可追溯到哪些会话、消息和提取任务。会话删除后仍保留记忆本身。"""

    __tablename__ = "copilot_memory_sources"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_copilot_memory_sources_tenant_id"),
        UniqueConstraint(
            "tenant_id",
            "memory_id",
            "extraction_job_id",
            "message_id",
            name="uq_copilot_memory_sources_job_message",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "memory_id"],
            ["copilot_user_memories.tenant_id", "copilot_user_memories.id"],
            ondelete="CASCADE",
            name="fk_copilot_memory_sources_memory",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id", "conversation_id"],
            [
                "copilot_conversations.tenant_id",
                "copilot_conversations.user_id",
                "copilot_conversations.id",
            ],
            ondelete="SET NULL",
            name="fk_copilot_memory_sources_conversation",
        ),
        Index("ix_copilot_memory_sources_memory", "tenant_id", "memory_id"),
        Index("ix_copilot_memory_sources_conversation", "tenant_id", "conversation_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    memory_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    conversation_id: Mapped[int | None] = mapped_column(BigInteger)
    business_task_id: Mapped[int | None] = mapped_column(BigInteger)
    agent_run_id: Mapped[int | None] = mapped_column(BigInteger)
    message_id: Mapped[int | None] = mapped_column(BigInteger)
    extraction_job_id: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )


class MemoryRevision(TenantMixin, Base):
    """记忆变更记录。旧版本行保留为 SUPERSEDED/DELETED，本表保存操作轨迹。"""

    __tablename__ = "copilot_memory_revisions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_copilot_memory_revisions_tenant_id"),
        CheckConstraint(
            "operation IN ("
            "'CREATE','UPSERT','SUPERSEDE','DELETE','CONFIRM','REJECT','RESTORE',"
            "'PATCH','DEDUP','SHARE','UNSHARE','SCOPE')",
            name="ck_copilot_memory_revisions_operation",
        ),
        CheckConstraint(
            "actor IN ('USER','SYSTEM','EXTRACTION')",
            name="ck_copilot_memory_revisions_actor",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "memory_id"],
            ["copilot_user_memories.tenant_id", "copilot_user_memories.id"],
            ondelete="CASCADE",
            name="fk_copilot_memory_revisions_memory",
        ),
        Index("ix_copilot_memory_revisions_memory", "tenant_id", "memory_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    memory_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    memory_key: Mapped[str] = mapped_column(String(96), nullable=False)
    operation: Mapped[str] = mapped_column(String(16), nullable=False)
    actor: Mapped[str] = mapped_column(String(16), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(16))
    to_status: Mapped[str | None] = mapped_column(String(16))
    from_content: Mapped[str | None] = mapped_column(Text)
    to_content: Mapped[str | None] = mapped_column(Text)
    extraction_job_id: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )


class MemoryShareGrant(TimestampMixin, TenantMixin, Base):
    """用户授权某个服务读取自己的 USER_SHARED 记忆。撤销后新请求立即失效。"""

    __tablename__ = "copilot_memory_share_grants"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_copilot_memory_share_grants_tenant_id"),
        UniqueConstraint(
            "tenant_id",
            "user_id",
            "target_service",
            name="uq_copilot_memory_share_grants_target",
        ),
        CheckConstraint(
            "status IN ('ACTIVE','REVOKED')",
            name="ck_copilot_memory_share_grants_status",
        ),
        Index(
            "ix_copilot_memory_share_grants_owner",
            "tenant_id",
            "user_id",
            "status",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # 被授权读取 USER_SHARED 的目标服务，例如 knowledge。
    target_service: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="ACTIVE")
    granted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TenantMemory(TimestampMixin, TenantMixin, Base):
    """租户公共记忆。独立建表，不使用 user_id=0 绕过个人隔离。"""

    __tablename__ = "copilot_tenant_memories"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_copilot_tenant_memories_tenant_id"),
        CheckConstraint(
            "memory_type IN ("
            "'USER_PREFERENCE','USER_PROFILE','BUSINESS_PREFERENCE',"
            "'WORKFLOW_PREFERENCE','USER_CONSTRAINT')",
            name="ck_copilot_tenant_memories_type",
        ),
        CheckConstraint(
            "status IN ('CANDIDATE','ACTIVE','SUPERSEDED','DELETED')",
            name="ck_copilot_tenant_memories_status",
        ),
        CheckConstraint("version >= 1", name="ck_copilot_tenant_memories_version"),
        Index(
            "uq_copilot_tenant_memories_active_key",
            "tenant_id",
            "memory_key",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
        Index("ix_copilot_tenant_memories_status", "tenant_id", "status", "updated_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    memory_type: Mapped[str] = mapped_column(String(32), nullable=False)
    memory_key: Mapped[str] = mapped_column(String(96), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    structured_value: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="ACTIVE")
    source_service: Mapped[str] = mapped_column(String(32), nullable=False, server_default="copilot")
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    created_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MemoryCandidateIdempotency(TenantMixin, Base):
    """消费者候选写入幂等。网络重试同一 request_id 不得产生重复 CANDIDATE。"""

    __tablename__ = "copilot_memory_candidate_idempotency"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "id",
            name="uq_copilot_memory_candidate_idempotency_tenant_id",
        ),
        UniqueConstraint(
            "tenant_id",
            "user_id",
            "source_service",
            "request_id",
            name="uq_copilot_memory_candidate_idempotency_req",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_service: Mapped[str] = mapped_column(String(32), nullable=False)
    request_id: Mapped[str] = mapped_column(String(64), nullable=False)
    memory_id: Mapped[int | None] = mapped_column(BigInteger)
    skip_reason: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )


class MemoryAccessAudit(TenantMixin, Base):
    """记忆访问审计。只记录 ID/动作/拒绝原因，不记录记忆正文或 Token。"""

    __tablename__ = "copilot_memory_access_audits"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_copilot_memory_access_audits_tenant_id"),
        Index("ix_copilot_memory_access_audits_created", "tenant_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    caller_service: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    deny_reason: Mapped[str | None] = mapped_column(String(64))
    request_id: Mapped[str | None] = mapped_column(String(64))
    memory_ids: Mapped[list[int]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    memory_versions: Mapped[list[int]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
