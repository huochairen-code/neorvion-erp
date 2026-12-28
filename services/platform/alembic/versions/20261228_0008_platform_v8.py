"""Platform V8：失败生命周期、制品绑定与 CI 发布评估字段。

不新建评测任务、回归案例或门禁结果表。只扩展已有表以承担制品标识、
修复状态和发布评估幂等职责。

Revision ID: 20261228_0008
Revises: 20261227_0007
"""

from collections.abc import Sequence

revision: str = "20261228_0008"
down_revision: str | None = "20261227_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DDL = """
ALTER TABLE platform_eval_regression_cases
    ADD COLUMN IF NOT EXISTS failure_class VARCHAR(32) NOT NULL DEFAULT 'AI_CAPABILITY',
    ADD COLUMN IF NOT EXISTS first_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    ADD COLUMN IF NOT EXISTS actual_answer TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS evidence JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS runtime_versions JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS request_id VARCHAR(128),
    ADD COLUMN IF NOT EXISTS severity VARCHAR(16) NOT NULL DEFAULT 'MEDIUM',
    ADD COLUMN IF NOT EXISTS root_cause TEXT,
    ADD COLUMN IF NOT EXISTS is_critical BOOLEAN NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS dataset_kind VARCHAR(24) NOT NULL DEFAULT 'REGULAR',
    ADD COLUMN IF NOT EXISTS fix_status VARCHAR(24) NOT NULL DEFAULT 'DISCOVERED',
    ADD COLUMN IF NOT EXISTS sample_id BIGINT,
    ADD COLUMN IF NOT EXISTS experiment_id BIGINT,
    ADD COLUMN IF NOT EXISTS verified_job_id BIGINT,
    ADD COLUMN IF NOT EXISTS verified_commit_sha VARCHAR(64),
    ADD COLUMN IF NOT EXISTS expected_behavior JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS business_tags JSONB NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS fix_task_ref VARCHAR(160);
ALTER TABLE platform_eval_regression_cases DROP CONSTRAINT IF EXISTS ck_platform_eval_regression_failure_class;
ALTER TABLE platform_eval_regression_cases
    ADD CONSTRAINT ck_platform_eval_regression_failure_class
    CHECK (failure_class IN ('AI_CAPABILITY','INFRA','EVALUATOR','SECURITY','USER_FEEDBACK'));
ALTER TABLE platform_eval_regression_cases DROP CONSTRAINT IF EXISTS ck_platform_eval_regression_fix_status;
ALTER TABLE platform_eval_regression_cases
    ADD CONSTRAINT ck_platform_eval_regression_fix_status
    CHECK (fix_status IN ('DISCOVERED','TRIAGED','DATASET_READY','FIXING','VERIFIED','RELEASED','REOPENED'));
ALTER TABLE platform_eval_regression_cases DROP CONSTRAINT IF EXISTS ck_platform_eval_regression_dataset_kind;
ALTER TABLE platform_eval_regression_cases
    ADD CONSTRAINT ck_platform_eval_regression_dataset_kind
    CHECK (dataset_kind IN ('REGULAR','CRITICAL','SECURITY','HOLDOUT'));
CREATE INDEX IF NOT EXISTS ix_platform_eval_regression_fix
    ON platform_eval_regression_cases (tenant_id, fix_status, failure_class);

ALTER TABLE platform_governance_samples
    ADD COLUMN IF NOT EXISTS severity VARCHAR(16) NOT NULL DEFAULT 'MEDIUM',
    ADD COLUMN IF NOT EXISTS root_cause TEXT,
    ADD COLUMN IF NOT EXISTS is_critical BOOLEAN NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS dataset_kind VARCHAR(24) NOT NULL DEFAULT 'REGULAR',
    ADD COLUMN IF NOT EXISTS regression_case_id BIGINT,
    ADD COLUMN IF NOT EXISTS expected_behavior JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS business_tags JSONB NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS fix_task_ref VARCHAR(160),
    ADD COLUMN IF NOT EXISTS occurrence_count BIGINT NOT NULL DEFAULT 1;
CREATE INDEX IF NOT EXISTS ix_platform_samples_regression
    ON platform_governance_samples (regression_case_id);

ALTER TABLE platform_eval_jobs
    ADD COLUMN IF NOT EXISTS git_commit_sha VARCHAR(64),
    ADD COLUMN IF NOT EXISTS image_digest VARCHAR(128),
    ADD COLUMN IF NOT EXISTS verification_class VARCHAR(32) NOT NULL DEFAULT 'DETERMINISTIC',
    ADD COLUMN IF NOT EXISTS artifact_identity JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE platform_eval_jobs DROP CONSTRAINT IF EXISTS ck_platform_eval_job_verification;
ALTER TABLE platform_eval_jobs
    ADD CONSTRAINT ck_platform_eval_job_verification
    CHECK (verification_class IN ('DETERMINISTIC','LIVE_CANDIDATE','HISTORICAL_RESCORE'));

ALTER TABLE platform_eval_plans DROP CONSTRAINT IF EXISTS ck_platform_eval_plan_trigger;
ALTER TABLE platform_eval_plans
    ADD CONSTRAINT ck_platform_eval_plan_trigger
    CHECK (trigger_kind IN ('MANUAL','INTERVAL','VERSION_CHANGE','CANDIDATE','COMMIT','PROMPT_CHANGE','MODEL_CHANGE','RAG_CHANGE'));
ALTER TABLE platform_eval_plans DROP CONSTRAINT IF EXISTS ck_platform_eval_plan_kind;
ALTER TABLE platform_eval_plans
    ADD CONSTRAINT ck_platform_eval_plan_kind
    CHECK (execution_kind IN ('REPLAY','SELECTOR_LIVE','INTENT_LIVE','LIVE','MOCK'));
ALTER TABLE platform_eval_plans
    ADD COLUMN IF NOT EXISTS allow_live_candidate BOOLEAN NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS trusted_live BOOLEAN NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS verification_class VARCHAR(32) NOT NULL DEFAULT 'DETERMINISTIC';

ALTER TABLE platform_release_assessments
    ADD COLUMN IF NOT EXISTS git_commit_sha VARCHAR(64),
    ADD COLUMN IF NOT EXISTS image_digest VARCHAR(128),
    ADD COLUMN IF NOT EXISTS service_version VARCHAR(64),
    ADD COLUMN IF NOT EXISTS dataset_version BIGINT,
    ADD COLUMN IF NOT EXISTS gate_policy_version INTEGER,
    ADD COLUMN IF NOT EXISTS candidate_environment VARCHAR(64),
    ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(160),
    ADD COLUMN IF NOT EXISTS waiver_expires_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS artifact_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS ci_actor VARCHAR(128);
CREATE UNIQUE INDEX IF NOT EXISTS uq_platform_release_idempotency
    ON platform_release_assessments (idempotency_key)
    WHERE idempotency_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_platform_release_sha
    ON platform_release_assessments (git_commit_sha, tenant_id);

ALTER TABLE platform_quality_gate_results DROP CONSTRAINT IF EXISTS ck_platform_gate_result_status;
ALTER TABLE platform_quality_gate_results
    ADD CONSTRAINT ck_platform_gate_result_status
    CHECK (status IN ('PENDING','PASSED','FAILED','INCONCLUSIVE'));

INSERT INTO platform_quality_gate_policies (
    name, version, target_type, rules, allow_waiver, security_must_pass, created_by
)
SELECT
    'v8-example-release',
    1,
    'BOTH',
    '{"min_pass_rate": 0.9, "min_sample_size": 1, "max_pass_rate_drop_points": 0.02, "max_new_regressions": 0, "max_new_critical_regressions": 0, "max_security_hard_fails": 0, "required_cases_must_run": true, "min_coverage": 1.0, "max_evaluator_error_ratio": 0.0, "security_must_pass": true}'::jsonb,
    true,
    true,
    0
WHERE NOT EXISTS (
    SELECT 1 FROM platform_quality_gate_policies WHERE name = 'v8-example-release' AND version = 1
);
"""


def upgrade() -> None:
    from alembic import op

    op.execute(DDL)


def downgrade() -> None:
    from alembic import op

    op.execute(
        """
        DELETE FROM platform_quality_gate_policies WHERE name = 'v8-example-release' AND version = 1;
        ALTER TABLE platform_eval_jobs DROP COLUMN IF EXISTS git_commit_sha;
        ALTER TABLE platform_eval_jobs DROP COLUMN IF EXISTS image_digest;
        ALTER TABLE platform_eval_jobs DROP COLUMN IF EXISTS verification_class;
        ALTER TABLE platform_eval_jobs DROP COLUMN IF EXISTS artifact_identity;
        """
    )
