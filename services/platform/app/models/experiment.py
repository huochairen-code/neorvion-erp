"""AI 实验编排实体。评测执行仍复用 EvalJob / CaseResult。"""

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
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class PromptVersion(Base):
    """实验用 Prompt 版本。不替代源服务线上 Prompt，也不自动发布。"""

    __tablename__ = "platform_prompt_versions"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "purpose",
            "name",
            "version",
            name="uq_platform_prompt_version",
        ),
        Index("ix_platform_prompt_versions_tenant", "tenant_id", "purpose"),
        CheckConstraint(
            "purpose IN ('AGENT_ANSWER','RAG_GENERATION','INTENT','JUDGE')",
            name="ck_platform_prompt_purpose",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    purpose: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    variables: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class Experiment(Base):
    __tablename__ = "platform_experiments"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_platform_experiment_idempotency"),
        Index("ix_platform_experiments_tenant_status", "tenant_id", "status", "created_at"),
        CheckConstraint(
            "status IN ('DRAFT','RUNNING','SUCCESS','PARTIAL','FAILED','CANCELLED')",
            name="ck_platform_experiment_status",
        ),
        CheckConstraint(
            "experiment_kind IN ('MODEL','PROMPT','RAG','MIXED')",
            name="ck_platform_experiment_kind",
        ),
        CheckConstraint(
            "source_service IN ('copilot','knowledge')",
            name="ck_platform_experiment_service",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    target_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("platform_eval_targets.id", ondelete="RESTRICT"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    hypothesis: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    source_service: Mapped[str] = mapped_column(String(32), nullable=False)
    experiment_kind: Mapped[str] = mapped_column(String(16), nullable=False, server_default="MIXED")
    execution_kind: Mapped[str] = mapped_column(String(32), nullable=False, server_default="LIVE")
    coverage_scope: Mapped[str] = mapped_column(String(32), nullable=False, server_default="SOURCE")
    enable_judge: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    source_dataset_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_dataset_version: Mapped[int | None] = mapped_column(BigInteger)
    repeat_count: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="1")
    max_samples: Mapped[int | None] = mapped_column(BigInteger)
    token_budget: Mapped[int | None] = mapped_column(BigInteger)
    cost_budget: Mapped[float | None] = mapped_column(Numeric(18, 8))
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="DRAFT")
    combo_warning: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    config_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    config_hash: Mapped[str | None] = mapped_column(String(64))
    comparability_notes: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    error_message: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(96), nullable=False)
    created_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    cancelled_by: Mapped[int | None] = mapped_column(BigInteger)
    cloned_from_id: Mapped[int | None] = mapped_column(BigInteger)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    frozen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class ExperimentVariant(Base):
    __tablename__ = "platform_experiment_variants"
    __table_args__ = (
        UniqueConstraint("experiment_id", "name", name="uq_platform_experiment_variant_name"),
        Index("ix_platform_experiment_variants_exp", "experiment_id", "role"),
        CheckConstraint("role IN ('BASELINE','VARIANT')", name="ck_platform_experiment_variant_role"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    experiment_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("platform_experiments.id", ondelete="CASCADE"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    sort_order: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    model_config_json: Mapped[dict[str, Any]] = mapped_column(
        "model_config",
        JSONB,
        nullable=False,
        server_default=text("'{}'::jsonb"),
    )
    prompt_version_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("platform_prompt_versions.id", ondelete="SET NULL"),
    )
    rag_config: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    config_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    config_hash: Mapped[str | None] = mapped_column(String(64))
    variable_keys: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )


class ExperimentRun(Base):
    __tablename__ = "platform_experiment_runs"
    __table_args__ = (
        UniqueConstraint(
            "experiment_id",
            "variant_id",
            "repeat_index",
            name="uq_platform_experiment_run_repeat",
        ),
        UniqueConstraint("idempotency_key", name="uq_platform_experiment_run_idempotency"),
        Index("ix_platform_experiment_runs_job", "eval_job_id"),
        Index("ix_platform_experiment_runs_status", "experiment_id", "status"),
        CheckConstraint(
            "status IN ('QUEUED','RUNNING','SUCCESS','FAILED','CANCELLED','PARTIAL')",
            name="ck_platform_experiment_run_status",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    experiment_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("platform_experiments.id", ondelete="CASCADE"),
        nullable=False,
    )
    variant_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("platform_experiment_variants.id", ondelete="CASCADE"),
        nullable=False,
    )
    eval_job_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("platform_eval_jobs.id", ondelete="SET NULL"),
    )
    repeat_index: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="1")
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="QUEUED")
    expected_config: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    actual_config: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    config_match: Mapped[bool | None] = mapped_column(Boolean)
    mismatch_reason: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(96), nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
