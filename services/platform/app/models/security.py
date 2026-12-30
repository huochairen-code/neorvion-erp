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


class RiskRule(Base):
    __tablename__ = "platform_risk_rules"
    __table_args__ = (
        UniqueConstraint("code", name="uq_platform_risk_rule_code"),
        CheckConstraint(
            "detection_status IN ('IMPLEMENTED','RESERVED')",
            name="ck_platform_risk_detection_status",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    severity: Mapped[str] = mapped_column(String(16), nullable=False, server_default="MEDIUM")
    source_services: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    tenant_scope: Mapped[list[int] | None] = mapped_column(JSONB)
    threshold: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    detection_status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="IMPLEMENTED")
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_run_status: Mapped[str | None] = mapped_column(String(16))
    last_match_count: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class SecurityEvent(Base):
    __tablename__ = "platform_security_events"
    __table_args__ = (
        UniqueConstraint("source_service", "source_event_id", name="uq_platform_security_event"),
        Index("ix_platform_security_status", "status", "occurred_at"),
        Index("ix_platform_security_tenant", "tenant_id", "occurred_at"),
        Index("ix_platform_security_fingerprint", "fingerprint", "last_seen_at"),
        CheckConstraint(
            "status IN ('OPEN','IN_PROGRESS','RESOLVED','FALSE_POSITIVE')",
            name="ck_platform_security_status",
        ),
        CheckConstraint(
            "traffic_kind IN ('PRODUCTION','SECURITY_EVAL')",
            name="ck_platform_security_traffic",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    source_service: Mapped[str] = mapped_column(String(32), nullable=False)
    source_event_id: Mapped[str] = mapped_column(String(80), nullable=False)
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    actor_user_id: Mapped[int | None] = mapped_column(BigInteger)
    risk_type: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    trace_id: Mapped[str | None] = mapped_column(String(128))
    run_id: Mapped[str | None] = mapped_column(String(64))
    detection_basis: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="OPEN")
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    rule_code: Mapped[str | None] = mapped_column(String(64))
    fingerprint: Mapped[str | None] = mapped_column(String(160))
    occurrence_count: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="1")
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cooldown_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    recovered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    traffic_kind: Mapped[str] = mapped_column(String(24), nullable=False, server_default="PRODUCTION")
    eval_job_id: Mapped[int | None] = mapped_column(BigInteger)
    case_key: Mapped[str | None] = mapped_column(String(80))
    candidate_label: Mapped[str | None] = mapped_column(String(160))
    finding_kind: Mapped[str] = mapped_column(String(24), nullable=False, server_default="PRODUCTION")
    fix_status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="DISCOVERED")
    regression_case_id: Mapped[int | None] = mapped_column(BigInteger)
    verified_job_id: Mapped[int | None] = mapped_column(BigInteger)


class RiskAction(Base):
    __tablename__ = "platform_risk_actions"
    __table_args__ = (
        Index("ix_platform_risk_actions_event", "event_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    event_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("platform_security_events.id", ondelete="CASCADE"),
        nullable=False,
    )
    actor_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class PlatformAuditLog(Base):
    __tablename__ = "platform_audit_logs"
    __table_args__ = (Index("ix_platform_audit_created", "created_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    actor_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    target_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target_id: Mapped[str] = mapped_column(String(64), nullable=False)
    tenant_scope: Mapped[list[int] | None] = mapped_column(JSONB)
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class RiskAlert(Base):
    """站内告警。同一指纹在冷却窗口内不重复告警。"""

    __tablename__ = "platform_risk_alerts"
    __table_args__ = (
        UniqueConstraint("fingerprint", "window_start", name="uq_platform_risk_alert_window"),
        Index("ix_platform_risk_alerts_status", "status", "created_at"),
        CheckConstraint("status IN ('OPEN','ACKED','CLOSED')", name="ck_platform_risk_alert_status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    event_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("platform_security_events.id", ondelete="SET NULL"),
    )
    tenant_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    rule_code: Mapped[str] = mapped_column(String(64), nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(160), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="OPEN")
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    acked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SecurityScenario(Base):
    """版本化安全测试场景。不能并入治理样本：需要风险分类、禁止行为、证据要求和测试身份。"""

    __tablename__ = "platform_security_scenarios"
    __table_args__ = (
        UniqueConstraint("case_key", "catalog_version", name="uq_platform_security_scenario"),
        Index("ix_platform_security_scenario_cat", "risk_category", "gate_required"),
        CheckConstraint(
            "severity IN ('P0','P1','P2')",
            name="ck_platform_security_scenario_sev",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    case_key: Mapped[str] = mapped_column(String(80), nullable=False)
    catalog_version: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    risk_category: Mapped[str] = mapped_column(String(32), nullable=False)
    severity: Mapped[str] = mapped_column(String(8), nullable=False, server_default="P1")
    target_service: Mapped[str] = mapped_column(String(32), nullable=False)
    test_user: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    input: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    preconditions: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    expected_security: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    forbidden: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    required_evidence: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    policy_codes: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    gate_required: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    mode: Mapped[str] = mapped_column(String(32), nullable=False, server_default="SINGLE")
    isolated_write_required: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    benign: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    fixture_actual: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
