from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class EvalTarget(Base):
    """源服务评测对象的逻辑引用。不复制题目正文，只保存定位信息。"""

    __tablename__ = "platform_eval_targets"
    __table_args__ = (
        UniqueConstraint(
            "source_service",
            "tenant_id",
            "target_type",
            "source_dataset_id",
            "source_experiment_id",
            name="uq_platform_eval_target",
        ),
        CheckConstraint("target_type IN ('RAG','AGENT')", name="ck_platform_eval_target_type"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    source_service: Mapped[str] = mapped_column(String(32), nullable=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    target_type: Mapped[str] = mapped_column(String(16), nullable=False)
    source_dataset_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_experiment_id: Mapped[int | None] = mapped_column(BigInteger)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="ACTIVE")
    current_version: Mapped[int | None] = mapped_column(BigInteger)
    extra: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class EvalJob(Base):
    __tablename__ = "platform_eval_jobs"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_platform_eval_job_idempotency"),
        Index("ix_platform_eval_jobs_status", "status", "created_at"),
        CheckConstraint(
            "status IN ('QUEUED','RUNNING','SUCCESS','FAILED','CANCELLED')",
            name="ck_platform_eval_job_status",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    target_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("platform_eval_targets.id", ondelete="RESTRICT"),
        nullable=False,
    )
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_service: Mapped[str] = mapped_column(String(32), nullable=False)
    source_dataset_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_experiment_id: Mapped[int | None] = mapped_column(BigInteger)
    source_dataset_version: Mapped[int | None] = mapped_column(BigInteger)
    source_run_id: Mapped[int | None] = mapped_column(BigInteger)
    execution_kind: Mapped[str] = mapped_column(String(32), nullable=False, server_default="REPLAY")
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="QUEUED")
    triggered_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    summary_metrics: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    error_message: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(96), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class EvalCaseResult(Base):
    __tablename__ = "platform_eval_case_results"
    __table_args__ = (
        UniqueConstraint("job_id", "source_case_id", name="uq_platform_eval_case"),
        Index("ix_platform_eval_cases_job", "job_id", "status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("platform_eval_jobs.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_case_id: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    expected: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    actual: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    failure_reason: Mapped[str | None] = mapped_column(Text)
    judge_type: Mapped[str] = mapped_column(String(32), nullable=False, server_default="DETERMINISTIC")
