"""V10 模型治理实体。用量账本与源服务 ModelCall 分开，禁止两边相加。"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ModelProvider(Base):
    __tablename__ = "platform_model_providers"
    __table_args__ = (UniqueConstraint("provider_key", name="uq_platform_model_provider_key"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    provider_key: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    protocol: Mapped[str] = mapped_column(String(32), nullable=False, server_default="openai_compat")
    credential_ref: Mapped[str] = mapped_column(String(64), nullable=False, server_default="")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    extra: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class ModelRegistry(Base):
    __tablename__ = "platform_model_registry"
    __table_args__ = (
        UniqueConstraint("model_key", name="uq_platform_model_registry_key"),
        CheckConstraint("model_type IN ('CHAT','EMBEDDING','RERANK','IMAGE')", name="ck_platform_model_type"),
        CheckConstraint(
            "health_state IN ('UNKNOWN','REGISTERED','CONFIGURED','HEALTHY','UNHEALTHY','VERIFIED')",
            name="ck_platform_model_health",
        ),
        Index("ix_platform_model_registry_type", "model_type", "enabled"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    provider_key: Mapped[str] = mapped_column(String(64), nullable=False)
    model_key: Mapped[str] = mapped_column(String(128), nullable=False)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    provider_model_id: Mapped[str] = mapped_column(String(160), nullable=False)
    model_type: Mapped[str] = mapped_column(String(16), nullable=False)
    capabilities: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    context_window: Mapped[int | None] = mapped_column(Integer)
    max_output_tokens: Mapped[int | None] = mapped_column(Integer)
    stream: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    function_calling: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    multimodal: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    embedding_dimensions: Mapped[int | None] = mapped_column(Integer)
    embedding_index_version: Mapped[str | None] = mapped_column(String(64))
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    health_state: Mapped[str] = mapped_column(String(16), nullable=False, server_default="REGISTERED")
    health_detail: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    timeout_seconds: Mapped[float | None] = mapped_column(Numeric(10, 3))
    max_concurrency: Mapped[int | None] = mapped_column(Integer)
    rpm: Mapped[int | None] = mapped_column(Integer)
    tpm: Mapped[int | None] = mapped_column(Integer)
    region: Mapped[str | None] = mapped_column(String(64))
    pricing_version: Mapped[str | None] = mapped_column(String(64))
    consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    last_health_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    config_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class ModelPricingVersion(Base):
    __tablename__ = "platform_model_pricing_versions"
    __table_args__ = (
        UniqueConstraint("model_key", "pricing_version", name="uq_platform_model_pricing_version"),
        Index("ix_platform_model_pricing_effective", "model_key", "effective_from"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    model_key: Mapped[str] = mapped_column(String(128), nullable=False)
    pricing_version: Mapped[str] = mapped_column(String(64), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    unit: Mapped[str] = mapped_column(String(32), nullable=False, server_default="token")
    input_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    output_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    cached_input_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    unit_quantity: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="1000000")
    image_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    rerank_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class ModelRoutingPolicy(Base):
    __tablename__ = "platform_model_routing_policies"
    __table_args__ = (
        UniqueConstraint("alias", "version", name="uq_platform_routing_alias_version"),
        Index("ix_platform_routing_alias", "alias", "enabled", "priority"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    alias: Mapped[str] = mapped_column(String(96), nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False, server_default="1")
    model_type: Mapped[str] = mapped_column(String(16), nullable=False, server_default="CHAT")
    primary_model_key: Mapped[str | None] = mapped_column(String(128))
    fallback_model_keys: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    allowed_model_keys: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    tenant_ids: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    source_services: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    required_capabilities: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    max_cost: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    allow_fallback: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    priority: Mapped[int] = mapped_column(Integer, nullable=False, server_default="100")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    extra: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_by: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class ModelBudget(Base):
    __tablename__ = "platform_model_budgets"
    __table_args__ = (
        UniqueConstraint("scope_type", "scope_id", "period_kind", "currency", name="uq_platform_model_budget_scope"),
        CheckConstraint(
            "scope_type IN ('PLATFORM','TENANT','USER','SCENE','EVAL','REQUEST')",
            name="ck_platform_model_budget_scope",
        ),
        CheckConstraint("period_kind IN ('DAY','MONTH','CUSTOM')", name="ck_platform_model_budget_period_kind"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    scope_type: Mapped[str] = mapped_column(String(16), nullable=False)
    scope_id: Mapped[str] = mapped_column(String(64), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    period_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    soft_ratio: Mapped[Decimal] = mapped_column(Numeric(8, 4), nullable=False, server_default="0.8")
    hard_limit: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    extra: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_by: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class ModelBudgetPeriod(Base):
    __tablename__ = "platform_model_budget_periods"
    __table_args__ = (
        UniqueConstraint("budget_id", "period_start", "period_end", name="uq_platform_model_budget_period"),
        CheckConstraint(
            "status IN ('OK','SOFT','HARD','PAUSED')",
            name="ck_platform_model_budget_period_status",
        ),
        Index("ix_platform_budget_period_window", "period_start", "period_end"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    budget_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("platform_model_budgets.id", ondelete="CASCADE"), nullable=False
    )
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    limit_amount: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    reserved_amount: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False, server_default="0")
    settled_amount: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False, server_default="0")
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="OK")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class ModelBudgetReservation(Base):
    __tablename__ = "platform_model_budget_reservations"
    __table_args__ = (
        UniqueConstraint("reservation_id", name="uq_platform_model_reservation_id"),
        UniqueConstraint("source_service", "call_id", name="uq_platform_model_reservation_call"),
        CheckConstraint(
            "status IN ('PENDING','SETTLED','RELEASED','UNCERTAIN','EXPIRED','REJECTED')",
            name="ck_platform_model_reservation_status",
        ),
        Index("ix_platform_model_reservation_tenant", "tenant_id", "created_at"),
        Index("ix_platform_model_reservation_status", "status", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    reservation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    call_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_service: Mapped[str] = mapped_column(String(32), nullable=False)
    tenant_id: Mapped[int | None] = mapped_column(BigInteger)
    user_id: Mapped[int | None] = mapped_column(BigInteger)
    scene: Mapped[str | None] = mapped_column(String(96))
    run_id: Mapped[str | None] = mapped_column(String(96))
    model_key: Mapped[str | None] = mapped_column(String(128))
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    estimated_amount: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    settled_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    released_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    pricing_version: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="PENDING")
    uncertain: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    period_ids: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    extra: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ModelCallAttempt(Base):
    """网关账本。成本分析只读本表，不与源服务 ModelCall 相加。"""

    __tablename__ = "platform_model_call_attempts"
    __table_args__ = (
        UniqueConstraint("attempt_id", name="uq_platform_model_attempt_id"),
        UniqueConstraint("source_service", "call_id", "attempt_no", name="uq_platform_model_attempt_call"),
        Index("ix_platform_model_attempt_tenant", "tenant_id", "created_at"),
        Index("ix_platform_model_attempt_model", "actual_model", "created_at"),
        Index("ix_platform_model_attempt_scene", "business_purpose", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    attempt_id: Mapped[str] = mapped_column(String(64), nullable=False)
    call_id: Mapped[str] = mapped_column(String(64), nullable=False)
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    tenant_id: Mapped[int | None] = mapped_column(BigInteger)
    user_id: Mapped[int | None] = mapped_column(BigInteger)
    source_service: Mapped[str] = mapped_column(String(32), nullable=False)
    business_purpose: Mapped[str | None] = mapped_column(String(96))
    request_id: Mapped[str | None] = mapped_column(String(64))
    trace_id: Mapped[str | None] = mapped_column(String(128))
    run_id: Mapped[str | None] = mapped_column(String(96))
    provider: Mapped[str] = mapped_column(String(64), nullable=False, server_default="")
    requested_model: Mapped[str | None] = mapped_column(String(160))
    selected_model: Mapped[str | None] = mapped_column(String(160))
    actual_model: Mapped[str | None] = mapped_column(String(160))
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    input_tokens: Mapped[int | None] = mapped_column(BigInteger)
    output_tokens: Mapped[int | None] = mapped_column(BigInteger)
    cached_tokens: Mapped[int | None] = mapped_column(BigInteger)
    embedding_tokens: Mapped[int | None] = mapped_column(BigInteger)
    rerank_documents: Mapped[int | None] = mapped_column(Integer)
    image_count: Mapped[int | None] = mapped_column(Integer)
    usage_source: Mapped[str] = mapped_column(String(32), nullable=False, server_default="UNKNOWN")
    estimated_cost: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    currency: Mapped[str | None] = mapped_column(String(8))
    pricing_version: Mapped[str | None] = mapped_column(String(64))
    cost_source: Mapped[str] = mapped_column(String(32), nullable=False, server_default="UNKNOWN")
    routing_policy_version: Mapped[str | None] = mapped_column(String(64))
    routing_reason: Mapped[str | None] = mapped_column(String(64))
    fallback_reason: Mapped[str | None] = mapped_column(String(64))
    reservation_id: Mapped[str | None] = mapped_column(String(64))
    governed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    uncertain: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    error_code: Mapped[int | None] = mapped_column(Integer)
    error_message: Mapped[str | None] = mapped_column(Text)
    extra: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class ModelBudgetEvent(Base):
    __tablename__ = "platform_model_budget_events"
    __table_args__ = (Index("ix_platform_model_budget_event_tenant", "tenant_id", "created_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int | None] = mapped_column(BigInteger)
    budget_id: Mapped[int | None] = mapped_column(BigInteger)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    call_id: Mapped[str | None] = mapped_column(String(64))
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))
