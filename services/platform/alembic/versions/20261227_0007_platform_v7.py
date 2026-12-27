"""Platform V7：AI 实验编排、方案与 Prompt 版本。

Revision ID: 20261227_0007
Revises: 20261226_0006
"""

from collections.abc import Sequence

revision: str = "20261227_0007"
down_revision: str | None = "20261226_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DDL = """
CREATE TABLE IF NOT EXISTS platform_prompt_versions (
    id BIGSERIAL PRIMARY KEY,
    tenant_id BIGINT NOT NULL,
    purpose VARCHAR(32) NOT NULL,
    name VARCHAR(128) NOT NULL,
    version VARCHAR(32) NOT NULL,
    content TEXT NOT NULL,
    variables JSONB NOT NULL DEFAULT '[]'::jsonb,
    content_hash VARCHAR(64) NOT NULL,
    created_by BIGINT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_platform_prompt_version UNIQUE (tenant_id, purpose, name, version),
    CONSTRAINT ck_platform_prompt_purpose CHECK (purpose IN ('AGENT_ANSWER','RAG_GENERATION','INTENT','JUDGE'))
);
CREATE INDEX IF NOT EXISTS ix_platform_prompt_versions_tenant
    ON platform_prompt_versions (tenant_id, purpose);

CREATE TABLE IF NOT EXISTS platform_experiments (
    id BIGSERIAL PRIMARY KEY,
    tenant_id BIGINT NOT NULL,
    target_id BIGINT NOT NULL REFERENCES platform_eval_targets(id) ON DELETE RESTRICT,
    name VARCHAR(128) NOT NULL,
    purpose TEXT NOT NULL DEFAULT '',
    hypothesis TEXT NOT NULL DEFAULT '',
    source_service VARCHAR(32) NOT NULL,
    experiment_kind VARCHAR(16) NOT NULL DEFAULT 'MIXED',
    execution_kind VARCHAR(32) NOT NULL DEFAULT 'LIVE',
    coverage_scope VARCHAR(32) NOT NULL DEFAULT 'SOURCE',
    enable_judge BOOLEAN NOT NULL DEFAULT false,
    source_dataset_id BIGINT NOT NULL,
    source_dataset_version BIGINT,
    repeat_count BIGINT NOT NULL DEFAULT 1,
    max_samples BIGINT,
    token_budget BIGINT,
    cost_budget NUMERIC(18, 8),
    status VARCHAR(16) NOT NULL DEFAULT 'DRAFT',
    combo_warning BOOLEAN NOT NULL DEFAULT false,
    config_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
    config_hash VARCHAR(64),
    comparability_notes JSONB NOT NULL DEFAULT '[]'::jsonb,
    error_message TEXT,
    idempotency_key VARCHAR(96) NOT NULL,
    created_by BIGINT NOT NULL,
    cancelled_by BIGINT,
    cloned_from_id BIGINT,
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    frozen_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_platform_experiment_idempotency UNIQUE (idempotency_key),
    CONSTRAINT ck_platform_experiment_status CHECK (status IN ('DRAFT','RUNNING','SUCCESS','PARTIAL','FAILED','CANCELLED')),
    CONSTRAINT ck_platform_experiment_kind CHECK (experiment_kind IN ('MODEL','PROMPT','RAG','MIXED')),
    CONSTRAINT ck_platform_experiment_service CHECK (source_service IN ('copilot','knowledge'))
);
CREATE INDEX IF NOT EXISTS ix_platform_experiments_tenant_status
    ON platform_experiments (tenant_id, status, created_at);

CREATE TABLE IF NOT EXISTS platform_experiment_variants (
    id BIGSERIAL PRIMARY KEY,
    experiment_id BIGINT NOT NULL REFERENCES platform_experiments(id) ON DELETE CASCADE,
    role VARCHAR(16) NOT NULL,
    name VARCHAR(128) NOT NULL,
    sort_order BIGINT NOT NULL DEFAULT 0,
    model_config JSONB NOT NULL DEFAULT '{}'::jsonb,
    prompt_version_id BIGINT REFERENCES platform_prompt_versions(id) ON DELETE SET NULL,
    rag_config JSONB NOT NULL DEFAULT '{}'::jsonb,
    config_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
    config_hash VARCHAR(64),
    variable_keys JSONB NOT NULL DEFAULT '[]'::jsonb,
    CONSTRAINT uq_platform_experiment_variant_name UNIQUE (experiment_id, name),
    CONSTRAINT ck_platform_experiment_variant_role CHECK (role IN ('BASELINE','VARIANT'))
);
CREATE INDEX IF NOT EXISTS ix_platform_experiment_variants_exp
    ON platform_experiment_variants (experiment_id, role);

CREATE TABLE IF NOT EXISTS platform_experiment_runs (
    id BIGSERIAL PRIMARY KEY,
    experiment_id BIGINT NOT NULL REFERENCES platform_experiments(id) ON DELETE CASCADE,
    variant_id BIGINT NOT NULL REFERENCES platform_experiment_variants(id) ON DELETE CASCADE,
    eval_job_id BIGINT REFERENCES platform_eval_jobs(id) ON DELETE SET NULL,
    repeat_index BIGINT NOT NULL DEFAULT 1,
    status VARCHAR(16) NOT NULL DEFAULT 'QUEUED',
    expected_config JSONB NOT NULL DEFAULT '{}'::jsonb,
    actual_config JSONB NOT NULL DEFAULT '{}'::jsonb,
    config_match BOOLEAN,
    mismatch_reason TEXT,
    idempotency_key VARCHAR(96) NOT NULL,
    error_message TEXT,
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_platform_experiment_run_repeat UNIQUE (experiment_id, variant_id, repeat_index),
    CONSTRAINT uq_platform_experiment_run_idempotency UNIQUE (idempotency_key),
    CONSTRAINT ck_platform_experiment_run_status CHECK (status IN ('QUEUED','RUNNING','SUCCESS','FAILED','CANCELLED','PARTIAL'))
);
CREATE INDEX IF NOT EXISTS ix_platform_experiment_runs_job
    ON platform_experiment_runs (eval_job_id);
CREATE INDEX IF NOT EXISTS ix_platform_experiment_runs_status
    ON platform_experiment_runs (experiment_id, status);
"""


def upgrade() -> None:
    from alembic import op

    op.execute(DDL)


def downgrade() -> None:
    from alembic import op

    op.execute("DROP TABLE IF EXISTS platform_experiment_runs")
    op.execute("DROP TABLE IF EXISTS platform_experiment_variants")
    op.execute("DROP TABLE IF EXISTS platform_experiments")
    op.execute("DROP TABLE IF EXISTS platform_prompt_versions")
