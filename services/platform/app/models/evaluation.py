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
        Index(
            "uq_platform_eval_job_plan_trigger",
            "plan_id",
            "trigger_key",
            unique=True,
            postgresql_where=text("plan_id IS NOT NULL AND trigger_key IS NOT NULL"),
        ),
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
    # 持续评测：计划关联、触发去重、超时与预算。最终状态只写 PostgreSQL。
    plan_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    trigger_kind: Mapped[str] = mapped_column(String(32), nullable=False, server_default="MANUAL")
    trigger_key: Mapped[str | None] = mapped_column(String(160))
    timeout_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    max_attempts: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="3")
    cancelled_by: Mapped[int | None] = mapped_column(BigInteger)
    token_budget: Mapped[int | None] = mapped_column(BigInteger)
    cost_budget: Mapped[float | None] = mapped_column(Numeric(18, 8))
    estimated_usage: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    actual_usage: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    coverage_scope: Mapped[str] = mapped_column(String(32), nullable=False, server_default="SOURCE")
    result_class: Mapped[str] = mapped_column(String(32), nullable=False, server_default="PENDING")
    engine_report: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    evaluator_versions: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    traffic_mark: Mapped[str] = mapped_column(String(32), nullable=False, server_default="")
    replay_of_job_id: Mapped[int | None] = mapped_column(BigInteger)
    git_commit_sha: Mapped[str | None] = mapped_column(String(64))
    image_digest: Mapped[str | None] = mapped_column(String(128))
    verification_class: Mapped[str] = mapped_column(String(32), nullable=False, server_default="DETERMINISTIC")
    artifact_identity: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    job_kind: Mapped[str] = mapped_column(String(32), nullable=False, server_default="EVAL")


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
    failure_class: Mapped[str] = mapped_column(String(32), nullable=False, server_default="NONE")
    hard_failed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    dimension_scores: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )


class EvalEvaluatorResult(Base):
    """单样本、单评估器结果。SKIPPED/ERROR 不得直接记为被测服务答错。"""

    __tablename__ = "platform_eval_evaluator_results"
    __table_args__ = (
        UniqueConstraint("job_id", "case_result_id", "evaluator_key", name="uq_platform_eval_evaluator"),
        Index("ix_platform_eval_evaluator_job", "job_id", "status"),
        CheckConstraint(
            "status IN ('PASS','FAIL','SKIPPED','ERROR')",
            name="ck_platform_eval_evaluator_status",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("platform_eval_jobs.id", ondelete="CASCADE"),
        nullable=False,
    )
    case_result_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("platform_eval_case_results.id", ondelete="CASCADE"),
        nullable=False,
    )
    evaluator_key: Mapped[str] = mapped_column(String(64), nullable=False)
    evaluator_type: Mapped[str] = mapped_column(String(32), nullable=False)
    rule_version: Mapped[str] = mapped_column(String(64), nullable=False, server_default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    score: Mapped[float | None] = mapped_column(Numeric(8, 5))
    threshold: Mapped[float | None] = mapped_column(Numeric(8, 5))
    reason: Mapped[str | None] = mapped_column(Text)
    evidence_refs: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    extra: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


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
        Index("ix_platform_eval_regression_fingerprint", "fingerprint"),
        CheckConstraint(
            "confirmation_status IN ('DRAFT','CONFIRMED','REJECTED')",
            name="ck_platform_eval_regression_status",
        ),
        CheckConstraint(
            "expected_origin IN ('EMPTY','HUMAN','LLM_ASSIST')",
            name="ck_platform_eval_regression_expected_origin",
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
    source_kind: Mapped[str] = mapped_column(String(32), nullable=False, server_default="MANUAL")
    detection_basis: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    suspected_stage: Mapped[str | None] = mapped_column(String(64))
    expected_origin: Mapped[str] = mapped_column(String(16), nullable=False, server_default="EMPTY")
    occurrence_count: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="1")
    fingerprint: Mapped[str | None] = mapped_column(String(160))
    dataset_version_id: Mapped[int | None] = mapped_column(BigInteger)
    source_run_id: Mapped[str | None] = mapped_column(String(64))
    security_event_id: Mapped[int | None] = mapped_column(BigInteger)
    promoted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_class: Mapped[str] = mapped_column(String(32), nullable=False, server_default="AI_CAPABILITY")
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    actual_answer: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    runtime_versions: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    request_id: Mapped[str | None] = mapped_column(String(128))
    severity: Mapped[str] = mapped_column(String(16), nullable=False, server_default="MEDIUM")
    root_cause: Mapped[str | None] = mapped_column(Text)
    is_critical: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    dataset_kind: Mapped[str] = mapped_column(String(24), nullable=False, server_default="REGULAR")
    fix_status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="DISCOVERED")
    sample_id: Mapped[int | None] = mapped_column(BigInteger)
    experiment_id: Mapped[int | None] = mapped_column(BigInteger)
    verified_job_id: Mapped[int | None] = mapped_column(BigInteger)
    verified_commit_sha: Mapped[str | None] = mapped_column(String(64))
    expected_behavior: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    business_tags: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    fix_task_ref: Mapped[str | None] = mapped_column(String(160))


class EvalPlan(Base):
    """持续评测计划。调度器只发现到期计划，Worker 执行，源服务跑评测。"""

    __tablename__ = "platform_eval_plans"
    __table_args__ = (
        Index("ix_platform_eval_plans_due", "enabled", "paused", "next_run_at"),
        Index("ix_platform_eval_plans_tenant", "tenant_id", "enabled"),
        CheckConstraint(
            "trigger_kind IN ('MANUAL','INTERVAL','VERSION_CHANGE','CANDIDATE','COMMIT','PROMPT_CHANGE','MODEL_CHANGE','RAG_CHANGE')",
            name="ck_platform_eval_plan_trigger",
        ),
        CheckConstraint(
            "execution_kind IN ('REPLAY','SELECTOR_LIVE','INTENT_LIVE','LIVE','MOCK')",
            name="ck_platform_eval_plan_kind",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    target_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("platform_eval_targets.id", ondelete="RESTRICT"),
        nullable=False,
    )
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_service: Mapped[str] = mapped_column(String(32), nullable=False)
    dataset_version_id: Mapped[int | None] = mapped_column(BigInteger)
    execution_kind: Mapped[str] = mapped_column(String(32), nullable=False, server_default="REPLAY")
    eval_config: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    scoring: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    baseline_job_id: Mapped[int | None] = mapped_column(BigInteger)
    gate_policy: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    trigger_kind: Mapped[str] = mapped_column(String(32), nullable=False, server_default="MANUAL")
    interval_minutes: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="1440")
    timeout_seconds: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="1800")
    max_retries: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="2")
    max_concurrency: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="1")
    max_samples: Mapped[int | None] = mapped_column(BigInteger)
    token_budget: Mapped[int | None] = mapped_column(BigInteger)
    cost_budget: Mapped[float | None] = mapped_column(Numeric(18, 8))
    min_interval_seconds: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="300")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    paused: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    last_triggered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    allow_live_candidate: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    trusted_live: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    verification_class: Mapped[str] = mapped_column(String(32), nullable=False, server_default="DETERMINISTIC")
