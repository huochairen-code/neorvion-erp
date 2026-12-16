"""业务 Task：跨多轮的用户目标，不是 AgentRun 内的专业子任务。"""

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


class BusinessTaskStatus(StrEnum):
    """业务目标状态。与某次 AgentRun 的 RUNNING/FAILED 分开。"""

    ACTIVE = "ACTIVE"
    WAITING_INPUT = "WAITING_INPUT"
    SUSPENDED = "SUSPENDED"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


class BusinessTask(TimestampMixin, TenantMixin, Base):
    """一项独立用户业务目标。一次目标可对应多次 AgentRun；补参复用同一行。"""

    __tablename__ = "copilot_business_tasks"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_copilot_business_tasks_tenant_id"),
        UniqueConstraint(
            "tenant_id",
            "conversation_id",
            "id",
            name="uq_copilot_business_tasks_conversation_id",
        ),
        UniqueConstraint(
            "tenant_id",
            "user_id",
            "conversation_id",
            "id",
            name="uq_copilot_business_tasks_owner_id",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id", "conversation_id"],
            [
                "copilot_conversations.tenant_id",
                "copilot_conversations.user_id",
                "copilot_conversations.id",
            ],
            ondelete="CASCADE",
            name="fk_copilot_business_tasks_conversation_owner",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id", "conversation_id", "origin_message_id"],
            [
                "copilot_messages.tenant_id",
                "copilot_messages.user_id",
                "copilot_messages.conversation_id",
                "copilot_messages.id",
            ],
            ondelete="RESTRICT",
            name="fk_copilot_business_tasks_origin_message",
        ),
        CheckConstraint(
            "status IN ('ACTIVE','WAITING_INPUT','SUSPENDED','COMPLETED','CANCELLED','EXPIRED')",
            name="ck_copilot_business_tasks_status",
        ),
        CheckConstraint("version >= 1", name="ck_copilot_business_tasks_version"),
        Index(
            "ix_copilot_business_tasks_owner_updated",
            "tenant_id",
            "user_id",
            "conversation_id",
            "updated_at",
        ),
        Index(
            "ix_copilot_business_tasks_status",
            "tenant_id",
            "user_id",
            "conversation_id",
            "status",
        ),
        Index("ix_copilot_business_tasks_expiry", "status", "expires_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    conversation_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    origin_message_id: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="ACTIVE")
    goal: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    task_type: Mapped[str] = mapped_column(String(64), nullable=False, server_default="generic")
    confirmed_params: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    missing_params: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    entity_refs: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    constraints: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_agent_run_id: Mapped[int | None] = mapped_column(BigInteger)
