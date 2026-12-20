from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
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


class DataSource(Base):
    __tablename__ = "platform_data_sources"
    __table_args__ = (
        UniqueConstraint("service_code", name="uq_platform_data_source_code"),
        CheckConstraint(
            "status IN ('NEVER_SYNCED','CONNECTED','DEGRADED','DISCONNECTED')",
            name="ck_platform_data_source_status",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    service_code: Mapped[str] = mapped_column(String(32), nullable=False)
    service_type: Mapped[str] = mapped_column(String(32), nullable=False)
    display_name: Mapped[str] = mapped_column(String(64), nullable=False)
    base_url: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="NEVER_SYNCED")
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_sync_status: Mapped[str | None] = mapped_column(String(16))
    last_error: Mapped[str | None] = mapped_column(Text)
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class SyncCursor(Base):
    __tablename__ = "platform_sync_cursors"
    __table_args__ = (
        UniqueConstraint(
            "source_service",
            "tenant_id",
            "stream_name",
            name="uq_platform_sync_cursor",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    source_service: Mapped[str] = mapped_column(String(32), nullable=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    stream_name: Mapped[str] = mapped_column(String(64), nullable=False)
    cursor_value: Mapped[str] = mapped_column(Text, nullable=False, server_default="0")
    cursor_kind: Mapped[str] = mapped_column(String(32), nullable=False, server_default="id")
    last_source_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_item_count: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    lag_seconds: Mapped[int | None] = mapped_column(BigInteger)
    overlap_seconds: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="30")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class SyncJob(Base):
    __tablename__ = "platform_sync_jobs"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_platform_sync_job_idempotency"),
        Index("ix_platform_sync_jobs_created", "created_at"),
        Index("ix_platform_sync_jobs_status", "status", "lease_until"),
        CheckConstraint(
            "status IN ('QUEUED','RUNNING','SUCCESS','PARTIAL','FAILED')",
            name="ck_platform_sync_job_status",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    source_service: Mapped[str] = mapped_column(String(32), nullable=False)
    trigger: Mapped[str] = mapped_column(String(16), nullable=False, server_default="MANUAL")
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="QUEUED")
    actor_user_id: Mapped[int | None] = mapped_column(BigInteger)
    tenant_ids: Mapped[list[int]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    stats: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    error_message: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(96), nullable=False)
    attempt: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    max_attempts: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="3")
    worker_id: Mapped[str | None] = mapped_column(String(64))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    timeout_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class MetricSnapshot(Base):
    __tablename__ = "platform_metric_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "source_service",
            "tenant_id",
            "metric_key",
            "window_start",
            "window_end",
            name="uq_platform_metric_snapshot",
        ),
        Index("ix_platform_metrics_lookup", "source_service", "tenant_id", "captured_at"),
        CheckConstraint(
            "availability IN ('AVAILABLE','UNAVAILABLE','NOT_CONFIGURED')",
            name="ck_platform_metric_availability",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    source_service: Mapped[str] = mapped_column(String(32), nullable=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    metric_key: Mapped[str] = mapped_column(String(64), nullable=False)
    metric_value: Mapped[float | None] = mapped_column(Numeric(24, 6))
    currency: Mapped[str | None] = mapped_column(String(8))
    unit: Mapped[str | None] = mapped_column(String(32))
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    availability: Mapped[str] = mapped_column(String(16), nullable=False, server_default="AVAILABLE")
    unavailable_reason: Mapped[str | None] = mapped_column(Text)
    source_payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )


class RuntimeEvent(Base):
    __tablename__ = "platform_runtime_events"
    __table_args__ = (
        UniqueConstraint(
            "source_service",
            "source_record_id",
            "event_type",
            name="uq_platform_runtime_event",
        ),
        Index("ix_platform_events_tenant_time", "tenant_id", "occurred_at"),
        Index("ix_platform_events_run", "run_id"),
        Index("ix_platform_events_trace", "trace_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    source_service: Mapped[str] = mapped_column(String(32), nullable=False)
    source_record_id: Mapped[str] = mapped_column(String(64), nullable=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    trace_id: Mapped[str | None] = mapped_column(String(128))
    run_id: Mapped[str | None] = mapped_column(String(64))
    schema_version: Mapped[str] = mapped_column(String(16), nullable=False, server_default="v1")
    conversation_id: Mapped[str | None] = mapped_column(String(64))
    operation_name: Mapped[str | None] = mapped_column(String(128))
    duration_ms: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str | None] = mapped_column(String(32))
    span_id: Mapped[str | None] = mapped_column(String(128))
    parent_span_id: Mapped[str | None] = mapped_column(String(128))
    source_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
