"""V5 AI 数据治理：反馈、样本池、清洗记录、标注、发布关联。"""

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
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

SAMPLE_STATUSES = (
    "COLLECTED",
    "CLEANING",
    "CLEAN_FAILED",
    "INVALID",
    "PENDING_LABEL",
    "LABELED",
    "PENDING_REVIEW",
    "REJECTED",
    "APPROVED",
    "PUBLISHED",
    "ARCHIVED",
)
SAMPLE_SOURCES = (
    "USER_FEEDBACK",
    "AGENT_FAILURE",
    "TOOL_FAILURE",
    "RAG_QUALITY",
    "EVAL_FAILURE",
    "TRACE_MANUAL",
    "MANUAL_IMPORT",
)


class AiFeedback(Base):
    """从 Copilot / Knowledge 同步的用户反馈。源服务仍是用户侧真相。"""

    __tablename__ = "platform_ai_feedbacks"
    __table_args__ = (
        UniqueConstraint(
            "source_service",
            "tenant_id",
            "source_feedback_id",
            name="uq_platform_ai_feedback",
        ),
        Index("ix_platform_ai_feedbacks_tenant", "tenant_id", "created_at"),
        Index("ix_platform_ai_feedbacks_rating", "rating", "reason"),
        CheckConstraint("rating IN ('UP','DOWN')", name="ck_platform_ai_feedback_rating"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    source_service: Mapped[str] = mapped_column(String(32), nullable=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_feedback_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    conversation_id: Mapped[int | None] = mapped_column(BigInteger)
    message_id: Mapped[int | None] = mapped_column(BigInteger)
    task_id: Mapped[str | None] = mapped_column(String(64))
    run_id: Mapped[str | None] = mapped_column(String(64))
    trace_id: Mapped[str | None] = mapped_column(String(128))
    rating: Mapped[str] = mapped_column(String(8), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(32))
    comment: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    expected_answer: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    user_question: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    assistant_answer: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class GovernanceSample(Base):
    """待治理样本。原始快照与清洗结果分列，发布后不可原地改写。"""

    __tablename__ = "platform_governance_samples"
    __table_args__ = (
        UniqueConstraint("source_key", name="uq_platform_governance_sample_source"),
        Index("ix_platform_samples_status", "status", "created_at"),
        Index("ix_platform_samples_tenant", "tenant_id", "source_service", "created_at"),
        Index("ix_platform_samples_hash", "content_hash"),
        CheckConstraint(
            "status IN ("
            "'COLLECTED','CLEANING','CLEAN_FAILED','INVALID','PENDING_LABEL',"
            "'LABELED','PENDING_REVIEW','REJECTED','APPROVED','PUBLISHED','ARCHIVED'"
            ")",
            name="ck_platform_sample_status",
        ),
        CheckConstraint(
            "source_kind IN ("
            "'USER_FEEDBACK','AGENT_FAILURE','TOOL_FAILURE','RAG_QUALITY',"
            "'EVAL_FAILURE','TRACE_MANUAL','MANUAL_IMPORT'"
            ")",
            name="ck_platform_sample_source",
        ),
        CheckConstraint(
            "sample_kind IN ('COPILOT','RAG','MIXED')",
            name="ck_platform_sample_kind",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_service: Mapped[str] = mapped_column(String(32), nullable=False)
    source_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    sample_kind: Mapped[str] = mapped_column(String(16), nullable=False, server_default="COPILOT")
    source_key: Mapped[str] = mapped_column(String(220), nullable=False)
    source_record_id: Mapped[str] = mapped_column(String(96), nullable=False, server_default="")
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="COLLECTED")
    lock_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    user_question: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    actual_answer: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    original_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    cleaned_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    evidence_refs: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    quality_issues: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    content_hash: Mapped[str | None] = mapped_column(String(64))
    duplicate_of_id: Mapped[int | None] = mapped_column(BigInteger)
    contains_dynamic_facts: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    redaction_failed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    clean_rule_version: Mapped[str | None] = mapped_column(String(32))
    assigned_to: Mapped[int | None] = mapped_column(BigInteger)
    last_error: Mapped[str | None] = mapped_column(Text)
    feedback_id: Mapped[int | None] = mapped_column(BigInteger)
    trace_id: Mapped[str | None] = mapped_column(String(128))
    run_id: Mapped[str | None] = mapped_column(String(64))
    created_by: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    severity: Mapped[str] = mapped_column(String(16), nullable=False, server_default="MEDIUM")
    root_cause: Mapped[str | None] = mapped_column(Text)
    is_critical: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    dataset_kind: Mapped[str] = mapped_column(String(24), nullable=False, server_default="REGULAR")
    regression_case_id: Mapped[int | None] = mapped_column(BigInteger)
    expected_behavior: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    business_tags: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    fix_task_ref: Mapped[str | None] = mapped_column(String(160))
    occurrence_count: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="1")


class SampleCleanJob(Base):
    __tablename__ = "platform_sample_clean_jobs"
    __table_args__ = (
        Index("ix_platform_clean_jobs_status", "status", "lease_until"),
        CheckConstraint(
            "status IN ('QUEUED','RUNNING','SUCCESS','FAILED')",
            name="ck_platform_clean_job_status",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    sample_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("platform_governance_samples.id", ondelete="CASCADE"),
        nullable=False,
    )
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="QUEUED")
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="3")
    worker_id: Mapped[str | None] = mapped_column(String(64))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SampleCleanRun(Base):
    """一次清洗的不可变记录。不覆盖 original_snapshot。"""

    __tablename__ = "platform_sample_clean_runs"
    __table_args__ = (Index("ix_platform_clean_runs_sample", "sample_id", "created_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    sample_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("platform_governance_samples.id", ondelete="CASCADE"),
        nullable=False,
    )
    job_id: Mapped[int | None] = mapped_column(BigInteger)
    rule_version: Mapped[str] = mapped_column(String(32), nullable=False)
    result: Mapped[str] = mapped_column(String(24), nullable=False)
    issues: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    cleaned_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    reject_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class SampleAnnotation(Base):
    __tablename__ = "platform_sample_annotations"
    __table_args__ = (
        Index("ix_platform_annotations_sample", "sample_id", "created_at"),
        CheckConstraint(
            "origin IN ('HUMAN','RULE_ASSIST','LLM_ASSIST')",
            name="ck_platform_annotation_origin",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    sample_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("platform_governance_samples.id", ondelete="CASCADE"),
        nullable=False,
    )
    origin: Mapped[str] = mapped_column(String(16), nullable=False, server_default="HUMAN")
    confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    actor_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class SampleReview(Base):
    __tablename__ = "platform_sample_reviews"
    __table_args__ = (
        Index("ix_platform_reviews_sample", "sample_id", "created_at"),
        CheckConstraint(
            "decision IN ('APPROVE','REJECT','RELABEL','ARCHIVE')",
            name="ck_platform_review_decision",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    sample_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("platform_governance_samples.id", ondelete="CASCADE"),
        nullable=False,
    )
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    comment: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    actor_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class SamplePublication(Base):
    """治理样本与源评测案例的关联。重复发布同一数据集幂等。"""

    __tablename__ = "platform_sample_publications"
    __table_args__ = (
        UniqueConstraint(
            "sample_id",
            "target_id",
            name="uq_platform_sample_publication",
        ),
        Index("ix_platform_publications_sample", "sample_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    sample_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("platform_governance_samples.id", ondelete="RESTRICT"),
        nullable=False,
    )
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    target_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_service: Mapped[str] = mapped_column(String(32), nullable=False)
    source_dataset_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_case_id: Mapped[str] = mapped_column(String(96), nullable=False)
    source_dataset_version: Mapped[int | None] = mapped_column(BigInteger)
    frozen: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    actor_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
