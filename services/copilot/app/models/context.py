"""V18 任务级摘要与上下文快照。原文消息不得被摘要覆盖或删除。"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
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


class TaskSummaryStatus(StrEnum):
    READY = "READY"
    GENERATING = "GENERATING"
    FAILED = "FAILED"


class TaskSummary(TimestampMixin, TenantMixin, Base):
    """按业务 Task 增量压缩的历史摘要。权威业务数据仍在 Task.entity_refs / 实时工具。"""

    __tablename__ = "copilot_task_summaries"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_copilot_task_summaries_tenant_id"),
        UniqueConstraint(
            "tenant_id",
            "business_task_id",
            "version",
            name="uq_copilot_task_summaries_task_version",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id", "conversation_id"],
            [
                "copilot_conversations.tenant_id",
                "copilot_conversations.user_id",
                "copilot_conversations.id",
            ],
            ondelete="CASCADE",
            name="fk_copilot_task_summaries_conversation_owner",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id", "conversation_id", "business_task_id"],
            [
                "copilot_business_tasks.tenant_id",
                "copilot_business_tasks.user_id",
                "copilot_business_tasks.conversation_id",
                "copilot_business_tasks.id",
            ],
            ondelete="CASCADE",
            name="fk_copilot_task_summaries_task",
        ),
        CheckConstraint(
            "status IN ('READY','GENERATING','FAILED')",
            name="ck_copilot_task_summaries_status",
        ),
        CheckConstraint("version >= 1", name="ck_copilot_task_summaries_version"),
        Index(
            "ix_copilot_task_summaries_task",
            "tenant_id",
            "business_task_id",
            "version",
        ),
        Index(
            "uq_copilot_task_summaries_generating",
            "tenant_id",
            "business_task_id",
            unique=True,
            postgresql_where=text("status = 'GENERATING'"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    conversation_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    business_task_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="GENERATING")
    content: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    covered_through_message_id: Mapped[int | None] = mapped_column(BigInteger)
    source_message_ids: Mapped[list[int]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    model_name: Mapped[str | None] = mapped_column(String(64))
    error_code: Mapped[int | None] = mapped_column()
    generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ContextSnapshot(TenantMixin, Base):
    """本轮上下文来源的可追踪快照。不保存完整 Prompt、工具原文或凭证。"""

    __tablename__ = "copilot_context_snapshots"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_copilot_context_snapshots_tenant_id"),
        ForeignKeyConstraint(
            ["tenant_id", "user_id", "conversation_id"],
            [
                "copilot_conversations.tenant_id",
                "copilot_conversations.user_id",
                "copilot_conversations.id",
            ],
            ondelete="CASCADE",
            name="fk_copilot_context_snapshots_conversation_owner",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id", "conversation_id", "message_id"],
            [
                "copilot_messages.tenant_id",
                "copilot_messages.user_id",
                "copilot_messages.conversation_id",
                "copilot_messages.id",
            ],
            ondelete="CASCADE",
            name="fk_copilot_context_snapshots_message",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id", "conversation_id", "business_task_id"],
            [
                "copilot_business_tasks.tenant_id",
                "copilot_business_tasks.user_id",
                "copilot_business_tasks.conversation_id",
                "copilot_business_tasks.id",
            ],
            ondelete="SET NULL",
            name="fk_copilot_context_snapshots_task",
        ),
        CheckConstraint(
            "stage IN ('resolver_seed','execution','agent_round')",
            name="ck_copilot_context_snapshots_stage",
        ),
        Index(
            "ix_copilot_context_snapshots_message",
            "tenant_id",
            "message_id",
            "created_at",
        ),
        Index("ix_copilot_context_snapshots_expiry", "expires_at"),
        Index(
            "ix_copilot_context_snapshots_task",
            "tenant_id",
            "business_task_id",
            "created_at",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    conversation_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    message_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    agent_run_id: Mapped[int | None] = mapped_column(BigInteger)
    business_task_id: Mapped[int | None] = mapped_column(BigInteger)
    schema_version: Mapped[str] = mapped_column(String(16), nullable=False, server_default="v18")
    stage: Mapped[str] = mapped_column(String(24), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
