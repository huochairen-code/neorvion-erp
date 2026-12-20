from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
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
        Index("ix_platform_eval_jobs_lease", "status", "lease_until"),
        CheckConstraint(
            "status IN ('QUEUED','RUNNING','SUCCESS','FAILED','CANCELLED')",
            name="ck_platform_eval_job_status",
        ),
        CheckConstraint(
            "gate_status IN ('PENDING','PASSED','FAILED','INCONCLUSIVE')",
            name="ck_platform_eval_gate_status",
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
    config_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    dataset_content_hash: Mapped[str | None] = mapped_column(String(128))
    gate_status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="PENDING")
    gate_detail: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    attempt: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    worker_id: Mapped[str | None] = mapped_column(String(64))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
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
    attribution_code: Mapped[str] = mapped_column(String(64), nullable=False, server_default="UNKNOWN")
    attribution_source: Mapped[str] = mapped_column(String(16), nullable=False, server_default="AUTO")
    trace_id: Mapped[str | None] = mapped_column(String(128))


class EvalComparison(Base):
    """两次评测运行的版本对比。不兼容时 comparable=false，不得当作优化结论。"""

    __tablename__ = "platform_eval_comparisons"
    __table_args__ = (
        UniqueConstraint("baseline_job_id", "candidate_job_id", name="uq_platform_eval_comparison"),
        CheckConstraint(
            "comparable IN (true, false)",
            name="ck_platform_eval_comparison_flag",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    baseline_job_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("platform_eval_jobs.id", ondelete="RESTRICT"),
        nullable=False,
    )
    candidate_job_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("platform_eval_jobs.id", ondelete="RESTRICT"),
        nullable=False,
    )
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    comparable: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    incompatibility_reason: Mapped[str | None] = mapped_column(Text)
    matched_case_count: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    case_diff: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class EvalRegressionCase(Base):
    """从失败样本或 Trace 创建的回归候选。未确认前不得进入全局数据集。"""

    __tablename__ = "platform_eval_regression_cases"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "source_service",
            "source_case_id",
            "source_trace_id",
            name="uq_platform_eval_regression",
        ),
        Index("ix_platform_eval_regression_status", "confirmation_status", "created_at"),
        CheckConstraint(
            "confirmation_status IN ('DRAFT','CONFIRMED','REJECTED')",
            name="ck_platform_eval_regression_status",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_service: Mapped[str] = mapped_column(String(32), nullable=False)
    target_id: Mapped[int | None] = mapped_column(BigInteger)
    source_case_id: Mapped[str] = mapped_column(String(64), nullable=False, server_default="")
    source_trace_id: Mapped[str] = mapped_column(String(128), nullable=False, server_default="")
    question: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    failure_summary: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    expected: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    expected_tools: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    failure_reason: Mapped[str | None] = mapped_column(Text)
    attribution_code: Mapped[str] = mapped_column(String(64), nullable=False, server_default="UNKNOWN")
    confirmation_status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="DRAFT")
    created_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    confirmed_by: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
