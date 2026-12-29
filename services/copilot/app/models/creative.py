"""V2 创作任务。生成参数和供应商状态与素材库分离，结果只引用 material_id。"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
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


class CreativeTaskType(StrEnum):
    IMAGE_GENERATION = "IMAGE_GENERATION"
    IMAGE_EDIT = "IMAGE_EDIT"


class CreativeEntryPoint(StrEnum):
    IMAGE_PAGE = "IMAGE_PAGE"
    IMAGE_EDIT_PAGE = "IMAGE_EDIT_PAGE"
    MATERIAL_EDIT = "MATERIAL_EDIT"
    GENERATION_CONTINUE = "GENERATION_CONTINUE"
    HISTORY_RETRY = "HISTORY_RETRY"
    ADVERTISING_PAGE = "ADVERTISING_PAGE"


class CreativeInputRole(StrEnum):
    PRIMARY = "PRIMARY"
    REFERENCE = "REFERENCE"


class CreativeTaskStatus(StrEnum):
    PENDING = "PENDING"
    SUBMITTING = "SUBMITTING"
    RUNNING = "RUNNING"
    IMPORTING = "IMPORTING"
    SUCCEEDED = "SUCCEEDED"
    PARTIAL_SUCCESS = "PARTIAL_SUCCESS"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    SUBMISSION_UNKNOWN = "SUBMISSION_UNKNOWN"


TERMINAL_STATUSES = frozenset(
    {
        CreativeTaskStatus.SUCCEEDED,
        CreativeTaskStatus.PARTIAL_SUCCESS,
        CreativeTaskStatus.FAILED,
        CreativeTaskStatus.CANCELLED,
    }
)

ACTIVE_STATUSES = frozenset(
    {
        CreativeTaskStatus.PENDING,
        CreativeTaskStatus.SUBMITTING,
        CreativeTaskStatus.RUNNING,
        CreativeTaskStatus.IMPORTING,
        CreativeTaskStatus.SUBMISSION_UNKNOWN,
    }
)


class CreativeTask(TimestampMixin, TenantMixin, Base):
    __tablename__ = "copilot_creative_tasks"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_copilot_creative_tasks_tenant_id"),
        UniqueConstraint("tenant_id", "client_request_id", name="uq_copilot_creative_tasks_client_request"),
        CheckConstraint(
            "task_type IN ('IMAGE_GENERATION','IMAGE_EDIT')",
            name="ck_copilot_creative_tasks_type",
        ),
        CheckConstraint(
            "status IN ('PENDING','SUBMITTING','RUNNING','IMPORTING','SUCCEEDED',"
            "'PARTIAL_SUCCESS','FAILED','CANCELLED','SUBMISSION_UNKNOWN')",
            name="ck_copilot_creative_tasks_status",
        ),
        Index("ix_copilot_creative_tasks_list", "tenant_id", "status", "created_at"),
        Index("ix_copilot_creative_tasks_recover", "status", "poll_after", "lease_until"),
        Index("ix_copilot_creative_tasks_provider", "tenant_id", "provider_task_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    created_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    task_type: Mapped[str] = mapped_column(String(32), nullable=False, server_default="IMAGE_GENERATION")
    entry_point: Mapped[str] = mapped_column(String(32), nullable=False, server_default="IMAGE_PAGE")
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(80), nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    negative_prompt: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    provider_task_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    provider_request_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="PENDING")
    client_request_id: Mapped[str] = mapped_column(String(64), nullable=False)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    usage: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    lease_owner: Mapped[str | None] = mapped_column(String(80), nullable=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    poll_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    poll_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    download_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)


class CreativeTaskInput(TimestampMixin, TenantMixin, Base):
    __tablename__ = "copilot_creative_task_inputs"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_copilot_creative_task_inputs_tenant_id"),
        UniqueConstraint("tenant_id", "task_id", "input_index", name="uq_copilot_creative_task_inputs_index"),
        CheckConstraint("input_role IN ('PRIMARY','REFERENCE')", name="ck_copilot_creative_task_inputs_role"),
        ForeignKeyConstraint(
            ["tenant_id", "task_id"],
            ["copilot_creative_tasks.tenant_id", "copilot_creative_tasks.id"],
            ondelete="CASCADE",
            name="fk_copilot_creative_task_inputs_task",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "material_id"],
            ["copilot_materials.tenant_id", "copilot_materials.id"],
            ondelete="RESTRICT",
            name="fk_copilot_creative_task_inputs_material",
        ),
        Index("ix_copilot_creative_task_inputs_task", "tenant_id", "task_id"),
        Index("ix_copilot_creative_task_inputs_material", "tenant_id", "material_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    material_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    input_index: Mapped[int] = mapped_column(Integer, nullable=False)
    input_role: Mapped[str] = mapped_column(String(24), nullable=False, server_default="PRIMARY")
    material_checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    converted: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")


class CreativeTaskResult(TimestampMixin, TenantMixin, Base):
    __tablename__ = "copilot_creative_task_results"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_copilot_creative_task_results_tenant_id"),
        UniqueConstraint("tenant_id", "task_id", "output_index", name="uq_copilot_creative_task_results_output"),
        ForeignKeyConstraint(
            ["tenant_id", "task_id"],
            ["copilot_creative_tasks.tenant_id", "copilot_creative_tasks.id"],
            ondelete="CASCADE",
            name="fk_copilot_creative_task_results_task",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "material_id"],
            ["copilot_materials.tenant_id", "copilot_materials.id"],
            ondelete="RESTRICT",
            name="fk_copilot_creative_task_results_material",
        ),
        Index("ix_copilot_creative_task_results_task", "tenant_id", "task_id"),
        Index("ix_copilot_creative_task_results_material", "tenant_id", "material_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    material_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    output_index: Mapped[int] = mapped_column(Integer, nullable=False)


class CreativeTaskEvent(TenantMixin, Base):
    __tablename__ = "copilot_creative_task_events"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_copilot_creative_task_events_tenant_id"),
        ForeignKeyConstraint(
            ["tenant_id", "task_id"],
            ["copilot_creative_tasks.tenant_id", "copilot_creative_tasks.id"],
            ondelete="CASCADE",
            name="fk_copilot_creative_task_events_task",
        ),
        Index("ix_copilot_creative_task_events_task", "tenant_id", "task_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    task_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"), nullable=False)
