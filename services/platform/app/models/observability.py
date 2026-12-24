"""Platform 执行视图。由业务运行记录重建，不是源服务 OTel 采集。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class PlatformTrace(Base):
    """一次请求或任务的执行视图。view_kind=RECONSTRUCTED 表示由业务记录关联重建。"""

    __tablename__ = "platform_traces"
    __table_args__ = (
        UniqueConstraint("source_service", "tenant_id", "trace_id", name="uq_platform_trace"),
        Index("ix_platform_traces_tenant_time", "tenant_id", "started_at"),
        Index("ix_platform_traces_status", "status", "started_at"),
        CheckConstraint(
            "view_kind IN ('RECONSTRUCTED','COLLECTED')",
            name="ck_platform_trace_view_kind",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_service: Mapped[str] = mapped_column(String(32), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(128), nullable=False)
    view_kind: Mapped[str] = mapped_column(String(16), nullable=False, server_default="RECONSTRUCTED")
    otel_trace_id: Mapped[str | None] = mapped_column(String(32))
    request_type: Mapped[str | None] = mapped_column(String(32))
    execution_source: Mapped[str | None] = mapped_column(String(32))
    run_id: Mapped[str | None] = mapped_column(String(64))
    conversation_id: Mapped[str | None] = mapped_column(String(64))
    task_id: Mapped[str | None] = mapped_column(String(64))
    operation_name: Mapped[str] = mapped_column(String(128), nullable=False, server_default="request")
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="UNKNOWN")
    error_type: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int | None] = mapped_column(BigInteger)
    model_name: Mapped[str | None] = mapped_column(String(128))
    token_usage: Mapped[int | None] = mapped_column(BigInteger)
    estimated_cost: Mapped[float | None] = mapped_column(Numeric(18, 8))
    cost_currency: Mapped[str | None] = mapped_column(String(8))
    attributes: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class PlatformSpan(Base):
    __tablename__ = "platform_spans"
    __table_args__ = (
        UniqueConstraint(
            "source_service",
            "tenant_id",
            "trace_id",
            "span_id",
            name="uq_platform_span",
        ),
        Index("ix_platform_spans_trace", "tenant_id", "trace_id", "start_time"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_service: Mapped[str] = mapped_column(String(32), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(128), nullable=False)
    span_id: Mapped[str] = mapped_column(String(128), nullable=False)
    parent_span_id: Mapped[str | None] = mapped_column(String(128))
    operation_name: Mapped[str] = mapped_column(String(128), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="UNKNOWN")
    error_type: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)
    start_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int | None] = mapped_column(BigInteger)
    model_name: Mapped[str | None] = mapped_column(String(128))
    tool_name: Mapped[str | None] = mapped_column(String(64))
    token_usage: Mapped[int | None] = mapped_column(BigInteger)
    estimated_cost: Mapped[float | None] = mapped_column(Numeric(18, 8))
    has_io: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    attributes: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    io_preview: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
