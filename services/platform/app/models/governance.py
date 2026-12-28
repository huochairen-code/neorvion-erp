"""V3 治理对象：质量门禁策略/结果、发布评估、治理报告。

评测计划仍放在 evaluation 域。这些表保存人工决策和周期性统计，
不得只写入 Redis。
"""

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


class QualityGatePolicy(Base):
    """可版本化的质量门禁策略。历史结果必须引用评估当时的策略版本。"""

    __tablename__ = "platform_quality_gate_policies"
    __table_args__ = (
        UniqueConstraint("name", "version", name="uq_platform_gate_policy_version"),
        CheckConstraint(
            "target_type IN ('AGENT','RAG','BOTH')",
            name="ck_platform_gate_policy_target",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="1")
    target_type: Mapped[str] = mapped_column(String(16), nullable=False, server_default="BOTH")
    rules: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    allow_waiver: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    security_must_pass: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_by: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class QualityGateResult(Base):
    """一次门禁评估的不可变记录。评测未完成不得写成 PASSED。"""

    __tablename__ = "platform_quality_gate_results"
    __table_args__ = (
        Index("ix_platform_gate_results_candidate", "candidate_job_id", "created_at"),
        Index("ix_platform_gate_results_tenant", "tenant_id", "created_at"),
        CheckConstraint(
            "status IN ('PENDING','PASSED','FAILED','INCONCLUSIVE')",
            name="ck_platform_gate_result_status",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    policy_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("platform_quality_gate_policies.id", ondelete="SET NULL"),
    )
    policy_version: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="1")
    policy_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    baseline_job_id: Mapped[int | None] = mapped_column(BigInteger)
    candidate_job_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("platform_eval_jobs.id", ondelete="RESTRICT"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    failed_rules: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    key_failures: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    reason: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class ReleaseAssessment(Base):
    """发布质量判定。Platform 不自动部署，也不改生产 Prompt/Skill/工具权限。"""

    __tablename__ = "platform_release_assessments"
    __table_args__ = (
        Index("ix_platform_release_tenant", "tenant_id", "created_at"),
        CheckConstraint(
            "status IN ('DRAFT','RUNNING','PASSED','FAILED','INCONCLUSIVE','WAIVED','REJECTED')",
            name="ck_platform_release_status",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    candidate_label: Mapped[str] = mapped_column(String(160), nullable=False, server_default="")
    plan_id: Mapped[int | None] = mapped_column(BigInteger)
    target_id: Mapped[int | None] = mapped_column(BigInteger)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    baseline_job_id: Mapped[int | None] = mapped_column(BigInteger)
    candidate_job_id: Mapped[int | None] = mapped_column(BigInteger)
    gate_result_id: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="DRAFT")
    decision_reason: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[int | None] = mapped_column(BigInteger)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    security_blocking: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    comparison_id: Mapped[int | None] = mapped_column(BigInteger)
    extra: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    git_commit_sha: Mapped[str | None] = mapped_column(String(64))
    image_digest: Mapped[str | None] = mapped_column(String(128))
    service_version: Mapped[str | None] = mapped_column(String(64))
    dataset_version: Mapped[int | None] = mapped_column(BigInteger)
    gate_policy_version: Mapped[int | None] = mapped_column(BigInteger)
    candidate_environment: Mapped[str | None] = mapped_column(String(64))
    idempotency_key: Mapped[str | None] = mapped_column(String(160))
    waiver_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    artifact_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    ci_actor: Mapped[str | None] = mapped_column(String(128))


class GovernanceReport(Base):
    """确定性统计生成的治理报告。Markdown 正文可导出，指标不得由 LLM 改写。"""

    __tablename__ = "platform_governance_reports"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_platform_governance_report_key"),
        Index("ix_platform_reports_window", "period_kind", "window_start"),
        CheckConstraint(
            "period_kind IN ('DAILY','WEEKLY','CUSTOM')",
            name="ck_platform_report_period",
        ),
        CheckConstraint(
            "status IN ('QUEUED','RUNNING','SUCCESS','FAILED')",
            name="ck_platform_report_status",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    period_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    tenant_ids: Mapped[list[int]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="QUEUED")
    content_markdown: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    stats: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    data_gaps: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    ai_assisted: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    generated_by: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
