"""V20 用户长期记忆、提取任务、来源与变更历史。

隔离边界是 tenant_id + user_id。不把个人记忆提升为租户级或全局记忆。
不替代 V17 任务短期记忆或 V18 Envelope。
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


class UserMemorySetting(TimestampMixin, TenantMixin, Base):
    """每个租户用户一份记忆偏好。关闭自动提取不会删除已有记忆。"""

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


class UserMemory(TimestampMixin, TenantMixin, Base):
    """跨会话长期记忆。同一 memory_key 同时最多一条 ACTIVE 和一条 CANDIDATE。"""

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
            "uq_copilot_user_memories_active_key",
            "tenant_id",
            "user_id",
            "memory_key",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
        Index(
            "uq_copilot_user_memories_candidate_key",
            "tenant_id",
            "user_id",
            "memory_key",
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
            "'CREATE','UPSERT','SUPERSEDE','DELETE','CONFIRM','REJECT','RESTORE','PATCH','DEDUP')",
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
