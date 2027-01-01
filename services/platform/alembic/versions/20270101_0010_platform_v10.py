"""Platform V10：模型注册、路由、价格快照、预算账本与调用 Attempt。

复用源服务 ModelCall 作为 Copilot 执行证据，不把两边成本相加。
预算预占与结算以本库为权威来源。

Revision ID: 20270101_0010
Revises: 20261229_0009
"""

from collections.abc import Sequence

revision: str = "20270101_0010"
down_revision: str | None = "20261229_0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DDL = """
CREATE TABLE IF NOT EXISTS platform_model_providers (
    id BIGSERIAL PRIMARY KEY,
    provider_key VARCHAR(64) NOT NULL,
    display_name VARCHAR(128) NOT NULL,
    protocol VARCHAR(32) NOT NULL DEFAULT 'openai_compat',
    credential_ref VARCHAR(64) NOT NULL DEFAULT '',
    enabled BOOLEAN NOT NULL DEFAULT true,
    extra JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_platform_model_provider_key UNIQUE (provider_key)
);

CREATE TABLE IF NOT EXISTS platform_model_registry (
    id BIGSERIAL PRIMARY KEY,
    provider_key VARCHAR(64) NOT NULL,
    model_key VARCHAR(128) NOT NULL,
    display_name VARCHAR(160) NOT NULL,
    provider_model_id VARCHAR(160) NOT NULL,
    model_type VARCHAR(16) NOT NULL,
    capabilities JSONB NOT NULL DEFAULT '[]'::jsonb,
    context_window INTEGER,
    max_output_tokens INTEGER,
    stream BOOLEAN NOT NULL DEFAULT true,
    function_calling BOOLEAN NOT NULL DEFAULT false,
    multimodal BOOLEAN NOT NULL DEFAULT false,
    embedding_dimensions INTEGER,
    embedding_index_version VARCHAR(64),
    enabled BOOLEAN NOT NULL DEFAULT true,
    health_state VARCHAR(16) NOT NULL DEFAULT 'REGISTERED',
    health_detail TEXT NOT NULL DEFAULT '',
    timeout_seconds NUMERIC(10, 3),
    max_concurrency INTEGER,
    rpm INTEGER,
    tpm INTEGER,
    region VARCHAR(64),
    pricing_version VARCHAR(64),
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    last_health_at TIMESTAMPTZ,
    last_verified_at TIMESTAMPTZ,
    config_updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_platform_model_registry_key UNIQUE (model_key),
    CONSTRAINT ck_platform_model_type CHECK (model_type IN ('CHAT','EMBEDDING','RERANK','IMAGE')),
    CONSTRAINT ck_platform_model_health CHECK (health_state IN ('UNKNOWN','REGISTERED','CONFIGURED','HEALTHY','UNHEALTHY','VERIFIED'))
);
CREATE INDEX IF NOT EXISTS ix_platform_model_registry_type
    ON platform_model_registry (model_type, enabled);

CREATE TABLE IF NOT EXISTS platform_model_pricing_versions (
    id BIGSERIAL PRIMARY KEY,
    model_key VARCHAR(128) NOT NULL,
    pricing_version VARCHAR(64) NOT NULL,
    currency VARCHAR(8) NOT NULL,
    unit VARCHAR(32) NOT NULL DEFAULT 'token',
    input_price NUMERIC(18, 8),
    output_price NUMERIC(18, 8),
    cached_input_price NUMERIC(18, 8),
    unit_quantity BIGINT NOT NULL DEFAULT 1000000,
    image_price NUMERIC(18, 8),
    rerank_price NUMERIC(18, 8),
    snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
    effective_from TIMESTAMPTZ NOT NULL,
    created_by BIGINT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_platform_model_pricing_version UNIQUE (model_key, pricing_version)
);
CREATE INDEX IF NOT EXISTS ix_platform_model_pricing_effective
    ON platform_model_pricing_versions (model_key, effective_from);

CREATE TABLE IF NOT EXISTS platform_model_routing_policies (
    id BIGSERIAL PRIMARY KEY,
    alias VARCHAR(96) NOT NULL,
    version VARCHAR(32) NOT NULL DEFAULT '1',
    model_type VARCHAR(16) NOT NULL DEFAULT 'CHAT',
    primary_model_key VARCHAR(128),
    fallback_model_keys JSONB NOT NULL DEFAULT '[]'::jsonb,
    allowed_model_keys JSONB NOT NULL DEFAULT '[]'::jsonb,
    tenant_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    source_services JSONB NOT NULL DEFAULT '[]'::jsonb,
    required_capabilities JSONB NOT NULL DEFAULT '[]'::jsonb,
    max_cost NUMERIC(18, 8),
    allow_fallback BOOLEAN NOT NULL DEFAULT true,
    priority INTEGER NOT NULL DEFAULT 100,
    enabled BOOLEAN NOT NULL DEFAULT true,
    extra JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by BIGINT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_platform_routing_alias_version UNIQUE (alias, version)
);
CREATE INDEX IF NOT EXISTS ix_platform_routing_alias
    ON platform_model_routing_policies (alias, enabled, priority);

CREATE TABLE IF NOT EXISTS platform_model_budgets (
    id BIGSERIAL PRIMARY KEY,
    name VARCHAR(160) NOT NULL,
    scope_type VARCHAR(16) NOT NULL,
    scope_id VARCHAR(64) NOT NULL,
    currency VARCHAR(8) NOT NULL,
    amount NUMERIC(18, 8) NOT NULL,
    period_kind VARCHAR(16) NOT NULL,
    soft_ratio NUMERIC(8, 4) NOT NULL DEFAULT 0.8,
    hard_limit BOOLEAN NOT NULL DEFAULT true,
    enabled BOOLEAN NOT NULL DEFAULT true,
    extra JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by BIGINT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_platform_model_budget_scope UNIQUE (scope_type, scope_id, period_kind, currency),
    CONSTRAINT ck_platform_model_budget_scope CHECK (scope_type IN ('PLATFORM','TENANT','USER','SCENE','EVAL','REQUEST')),
    CONSTRAINT ck_platform_model_budget_period_kind CHECK (period_kind IN ('DAY','MONTH','CUSTOM'))
);

CREATE TABLE IF NOT EXISTS platform_model_budget_periods (
    id BIGSERIAL PRIMARY KEY,
    budget_id BIGINT NOT NULL REFERENCES platform_model_budgets(id) ON DELETE CASCADE,
    period_start TIMESTAMPTZ NOT NULL,
    period_end TIMESTAMPTZ NOT NULL,
    currency VARCHAR(8) NOT NULL,
    limit_amount NUMERIC(18, 8) NOT NULL,
    reserved_amount NUMERIC(18, 8) NOT NULL DEFAULT 0,
    settled_amount NUMERIC(18, 8) NOT NULL DEFAULT 0,
    status VARCHAR(16) NOT NULL DEFAULT 'OK',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_platform_model_budget_period UNIQUE (budget_id, period_start, period_end),
    CONSTRAINT ck_platform_model_budget_period_status CHECK (status IN ('OK','SOFT','HARD','PAUSED'))
);
CREATE INDEX IF NOT EXISTS ix_platform_budget_period_window
    ON platform_model_budget_periods (period_start, period_end);

CREATE TABLE IF NOT EXISTS platform_model_budget_reservations (
    id BIGSERIAL PRIMARY KEY,
    reservation_id VARCHAR(64) NOT NULL,
    call_id VARCHAR(64) NOT NULL,
    source_service VARCHAR(32) NOT NULL,
    tenant_id BIGINT,
    user_id BIGINT,
    scene VARCHAR(96),
    run_id VARCHAR(96),
    model_key VARCHAR(128),
    currency VARCHAR(8) NOT NULL,
    estimated_amount NUMERIC(18, 8) NOT NULL,
    settled_amount NUMERIC(18, 8),
    released_amount NUMERIC(18, 8),
    pricing_version VARCHAR(64),
    status VARCHAR(16) NOT NULL DEFAULT 'PENDING',
    uncertain BOOLEAN NOT NULL DEFAULT false,
    period_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    extra JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    settled_at TIMESTAMPTZ,
    CONSTRAINT uq_platform_model_reservation_id UNIQUE (reservation_id),
    CONSTRAINT uq_platform_model_reservation_call UNIQUE (source_service, call_id),
    CONSTRAINT ck_platform_model_reservation_status CHECK (status IN ('PENDING','SETTLED','RELEASED','UNCERTAIN','EXPIRED','REJECTED'))
);
CREATE INDEX IF NOT EXISTS ix_platform_model_reservation_tenant
    ON platform_model_budget_reservations (tenant_id, created_at);
CREATE INDEX IF NOT EXISTS ix_platform_model_reservation_status
    ON platform_model_budget_reservations (status, created_at);

CREATE TABLE IF NOT EXISTS platform_model_call_attempts (
    id BIGSERIAL PRIMARY KEY,
    attempt_id VARCHAR(64) NOT NULL,
    call_id VARCHAR(64) NOT NULL,
    attempt_no INTEGER NOT NULL DEFAULT 1,
    tenant_id BIGINT,
    user_id BIGINT,
    source_service VARCHAR(32) NOT NULL,
    business_purpose VARCHAR(96),
    request_id VARCHAR(64),
    trace_id VARCHAR(128),
    run_id VARCHAR(96),
    provider VARCHAR(64) NOT NULL DEFAULT '',
    requested_model VARCHAR(160),
    selected_model VARCHAR(160),
    actual_model VARCHAR(160),
    status VARCHAR(16) NOT NULL,
    duration_ms INTEGER,
    input_tokens BIGINT,
    output_tokens BIGINT,
    cached_tokens BIGINT,
    embedding_tokens BIGINT,
    rerank_documents INTEGER,
    image_count INTEGER,
    usage_source VARCHAR(32) NOT NULL DEFAULT 'UNKNOWN',
    estimated_cost NUMERIC(18, 8),
    currency VARCHAR(8),
    pricing_version VARCHAR(64),
    cost_source VARCHAR(32) NOT NULL DEFAULT 'UNKNOWN',
    routing_policy_version VARCHAR(64),
    routing_reason VARCHAR(64),
    fallback_reason VARCHAR(64),
    reservation_id VARCHAR(64),
    governed BOOLEAN NOT NULL DEFAULT false,
    uncertain BOOLEAN NOT NULL DEFAULT false,
    error_code INTEGER,
    error_message TEXT,
    extra JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_platform_model_attempt_id UNIQUE (attempt_id),
    CONSTRAINT uq_platform_model_attempt_call UNIQUE (source_service, call_id, attempt_no)
);
CREATE INDEX IF NOT EXISTS ix_platform_model_attempt_tenant
    ON platform_model_call_attempts (tenant_id, created_at);
CREATE INDEX IF NOT EXISTS ix_platform_model_attempt_model
    ON platform_model_call_attempts (actual_model, created_at);
CREATE INDEX IF NOT EXISTS ix_platform_model_attempt_scene
    ON platform_model_call_attempts (business_purpose, created_at);

CREATE TABLE IF NOT EXISTS platform_model_budget_events (
    id BIGSERIAL PRIMARY KEY,
    tenant_id BIGINT,
    budget_id BIGINT,
    event_type VARCHAR(32) NOT NULL,
    call_id VARCHAR(64),
    detail JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_platform_model_budget_event_tenant
    ON platform_model_budget_events (tenant_id, created_at);
"""


def upgrade() -> None:
    from alembic import op

    op.execute(DDL)


def downgrade() -> None:
    from alembic import op

    op.execute(
        """
        DROP TABLE IF EXISTS platform_model_budget_events;
        DROP TABLE IF EXISTS platform_model_call_attempts;
        DROP TABLE IF EXISTS platform_model_budget_reservations;
        DROP TABLE IF EXISTS platform_model_budget_periods;
        DROP TABLE IF EXISTS platform_model_budgets;
        DROP TABLE IF EXISTS platform_model_routing_policies;
        DROP TABLE IF EXISTS platform_model_pricing_versions;
        DROP TABLE IF EXISTS platform_model_registry;
        DROP TABLE IF EXISTS platform_model_providers;
        """
    )
