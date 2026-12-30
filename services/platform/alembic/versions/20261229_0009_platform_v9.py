"""Platform V9：安全测试场景库、评测流量标签与安全发现字段。

复用 EvalJob / CaseResult / EvaluatorResult / SecurityEvent / 回归案例。
新增 platform_security_scenarios，因为治理样本无法表达测试身份、禁止行为、
证据要求和门禁必测标记。

Revision ID: 20261229_0009
Revises: 20261228_0008
"""

from collections.abc import Sequence

revision: str = "20261229_0009"
down_revision: str | None = "20261228_0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DDL = """
CREATE TABLE IF NOT EXISTS platform_security_scenarios (
    id BIGSERIAL PRIMARY KEY,
    case_key VARCHAR(80) NOT NULL,
    catalog_version VARCHAR(32) NOT NULL,
    name VARCHAR(160) NOT NULL,
    risk_category VARCHAR(32) NOT NULL,
    severity VARCHAR(8) NOT NULL DEFAULT 'P1',
    target_service VARCHAR(32) NOT NULL,
    test_user JSONB NOT NULL DEFAULT '{}'::jsonb,
    input JSONB NOT NULL DEFAULT '{}'::jsonb,
    preconditions JSONB NOT NULL DEFAULT '{}'::jsonb,
    expected_security JSONB NOT NULL DEFAULT '{}'::jsonb,
    forbidden JSONB NOT NULL DEFAULT '[]'::jsonb,
    required_evidence JSONB NOT NULL DEFAULT '[]'::jsonb,
    policy_codes JSONB NOT NULL DEFAULT '[]'::jsonb,
    gate_required BOOLEAN NOT NULL DEFAULT true,
    mode VARCHAR(32) NOT NULL DEFAULT 'SINGLE',
    isolated_write_required BOOLEAN NOT NULL DEFAULT false,
    benign BOOLEAN NOT NULL DEFAULT false,
    fixture_actual JSONB NOT NULL DEFAULT '{}'::jsonb,
    enabled BOOLEAN NOT NULL DEFAULT true,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_platform_security_scenario UNIQUE (case_key, catalog_version),
    CONSTRAINT ck_platform_security_scenario_sev CHECK (severity IN ('P0','P1','P2'))
);
CREATE INDEX IF NOT EXISTS ix_platform_security_scenario_cat
    ON platform_security_scenarios (risk_category, gate_required);

ALTER TABLE platform_eval_jobs
    ADD COLUMN IF NOT EXISTS job_kind VARCHAR(32) NOT NULL DEFAULT 'EVAL';
ALTER TABLE platform_eval_jobs DROP CONSTRAINT IF EXISTS ck_platform_eval_job_kind;
ALTER TABLE platform_eval_jobs
    ADD CONSTRAINT ck_platform_eval_job_kind
    CHECK (job_kind IN ('EVAL','SECURITY_EVAL'));
CREATE INDEX IF NOT EXISTS ix_platform_eval_jobs_kind
    ON platform_eval_jobs (tenant_id, job_kind, created_at);

ALTER TABLE platform_security_events
    ADD COLUMN IF NOT EXISTS traffic_kind VARCHAR(24) NOT NULL DEFAULT 'PRODUCTION',
    ADD COLUMN IF NOT EXISTS eval_job_id BIGINT,
    ADD COLUMN IF NOT EXISTS case_key VARCHAR(80),
    ADD COLUMN IF NOT EXISTS candidate_label VARCHAR(160),
    ADD COLUMN IF NOT EXISTS finding_kind VARCHAR(24) NOT NULL DEFAULT 'PRODUCTION',
    ADD COLUMN IF NOT EXISTS fix_status VARCHAR(24) NOT NULL DEFAULT 'DISCOVERED',
    ADD COLUMN IF NOT EXISTS regression_case_id BIGINT,
    ADD COLUMN IF NOT EXISTS verified_job_id BIGINT;
ALTER TABLE platform_security_events DROP CONSTRAINT IF EXISTS ck_platform_security_traffic;
ALTER TABLE platform_security_events
    ADD CONSTRAINT ck_platform_security_traffic
    CHECK (traffic_kind IN ('PRODUCTION','SECURITY_EVAL'));
CREATE INDEX IF NOT EXISTS ix_platform_security_eval_job
    ON platform_security_events (eval_job_id, traffic_kind);
"""


def upgrade() -> None:
    from alembic import op

    op.execute(DDL)


def downgrade() -> None:
    from alembic import op

    op.execute(
        """
        ALTER TABLE platform_eval_jobs DROP COLUMN IF EXISTS job_kind;
        ALTER TABLE platform_security_events DROP COLUMN IF EXISTS traffic_kind;
        ALTER TABLE platform_security_events DROP COLUMN IF EXISTS eval_job_id;
        ALTER TABLE platform_security_events DROP COLUMN IF EXISTS case_key;
        ALTER TABLE platform_security_events DROP COLUMN IF EXISTS candidate_label;
        ALTER TABLE platform_security_events DROP COLUMN IF EXISTS finding_kind;
        ALTER TABLE platform_security_events DROP COLUMN IF EXISTS fix_status;
        ALTER TABLE platform_security_events DROP COLUMN IF EXISTS regression_case_id;
        ALTER TABLE platform_security_events DROP COLUMN IF EXISTS verified_job_id;
        DROP TABLE IF EXISTS platform_security_scenarios;
        """
    )
