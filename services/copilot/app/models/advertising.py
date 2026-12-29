"""V4 广告作品。业务记录与 CreativeTask / Material 分离，图片仍走既有创作任务。"""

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


class AdvertisingSourceType(StrEnum):
    ERP = "ERP"
    MANUAL = "MANUAL"


class AdvertisingStatus(StrEnum):
    DRAFT = "DRAFT"
    PLANNING = "PLANNING"
    PLAN_READY = "PLAN_READY"
    IMAGE_GENERATING = "IMAGE_GENERATING"
    COMPLETED = "COMPLETED"
    PARTIAL_SUCCESS = "PARTIAL_SUCCESS"
    FAILED = "FAILED"


class AdvertisingProject(TimestampMixin, TenantMixin, Base):
    __tablename__ = "copilot_advertising_projects"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_copilot_advertising_projects_tenant_id"),
        CheckConstraint("source_type IN ('ERP','MANUAL')", name="ck_copilot_advertising_projects_source"),
        CheckConstraint(
            "status IN ('DRAFT','PLANNING','PLAN_READY','IMAGE_GENERATING',"
            "'COMPLETED','PARTIAL_SUCCESS','FAILED')",
            name="ck_copilot_advertising_projects_status",
        ),
        Index("ix_copilot_advertising_projects_list", "tenant_id", "status", "created_at"),
        Index("ix_copilot_advertising_projects_product", "tenant_id", "erp_product_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    created_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    source_type: Mapped[str] = mapped_column(String(16), nullable=False)
    erp_product_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    erp_sku_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    product_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    platform: Mapped[str] = mapped_column(String(24), nullable=False, server_default="CUSTOM")
    market: Mapped[str] = mapped_column(String(32), nullable=False, server_default="US")
    language: Mapped[str] = mapped_column(String(16), nullable=False, server_default="en")
    style: Mapped[str] = mapped_column(String(32), nullable=False, server_default="lifestyle")
    form: Mapped[str] = mapped_column(String(32), nullable=False, server_default="product_ad")
    extra_requirements: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="DRAFT")
    current_revision_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AdvertisingRevision(TimestampMixin, TenantMixin, Base):
    __tablename__ = "copilot_advertising_revisions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_copilot_advertising_revisions_tenant_id"),
        UniqueConstraint("tenant_id", "project_id", "revision_index", name="uq_copilot_advertising_revisions_index"),
        ForeignKeyConstraint(
            ["tenant_id", "project_id"],
            ["copilot_advertising_projects.tenant_id", "copilot_advertising_projects.id"],
            ondelete="CASCADE",
            name="fk_copilot_advertising_revisions_project",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "creative_task_id"],
            ["copilot_creative_tasks.tenant_id", "copilot_creative_tasks.id"],
            ondelete="SET NULL",
            name="fk_copilot_advertising_revisions_task",
        ),
        Index("ix_copilot_advertising_revisions_project", "tenant_id", "project_id"),
        Index("ix_copilot_advertising_revisions_task", "tenant_id", "creative_task_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    revision_index: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    plan: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    plan_source: Mapped[str] = mapped_column(String(16), nullable=False, server_default="LLM")
    source_material_ids: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    image_size: Mapped[str] = mapped_column(String(32), nullable=False, server_default="1280*1280")
    image_ratio: Mapped[str] = mapped_column(String(16), nullable=False, server_default="1:1")
    image_n: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    prompt_extend: Mapped[bool] = mapped_column(nullable=False, server_default="true")
    watermark: Mapped[bool] = mapped_column(nullable=False, server_default="false")
    creative_task_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    image_client_request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    llm_model: Mapped[str | None] = mapped_column(String(80), nullable=True)
    llm_usage: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    warnings: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
