"""Platform V3 continuous evaluation, gates, releases and reports.

Revision ID: 20261220_0003
Revises: 20261220_0002
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20261220_0003"
down_revision: str | None = "20261220_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS platform_eval_plans (
            id BIGSERIAL PRIMARY KEY,
            name VARCHAR(128) NOT NULL,
            target_id BIGINT NOT NULL REFERENCES platform_eval_targets(id) ON DELETE RESTRICT,
            tenant_id BIGINT NOT NULL,
            source_service VARCHAR(32) NOT NULL,
            dataset_version_id BIGINT,
            execution_kind VARCHAR(32) NOT NULL DEFAULT 'REPLAY',
            eval_config JSONB NOT NULL DEFAULT '{}'::jsonb,
            scoring JSONB NOT NULL DEFAULT '{}'::jsonb,
            baseline_job_id BIGINT,
            gate_policy JSONB NOT NULL DEFAULT '{}'::jsonb,
            trigger_kind VARCHAR(32) NOT NULL DEFAULT 'MANUAL',
            interval_minutes BIGINT NOT NULL DEFAULT 1440,
            timeout_seconds BIGINT NOT NULL DEFAULT 1800,
            max_retries BIGINT NOT NULL DEFAULT 2,
            max_concurrency BIGINT NOT NULL DEFAULT 1,
            max_samples BIGINT,
            token_budget BIGINT,
            cost_budget NUMERIC(18, 8),
            min_interval_seconds BIGINT NOT NULL DEFAULT 300,
            enabled BOOLEAN NOT NULL DEFAULT TRUE,
            paused BOOLEAN NOT NULL DEFAULT FALSE,
            last_triggered_at TIMESTAMPTZ,
            next_run_at TIMESTAMPTZ,
            created_by BIGINT NOT NULL,
            created_at TIMESTAMPTZ DEFAULT now(),
            updated_at TIMESTAMPTZ DEFAULT now(),
            CONSTRAINT ck_platform_eval_plan_trigger
                CHECK (trigger_kind IN ('MANUAL','INTERVAL','VERSION_CHANGE','CANDIDATE')),
            CONSTRAINT ck_platform_eval_plan_kind
                CHECK (execution_kind IN ('REPLAY','SELECTOR_LIVE','INTENT_LIVE'))
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_platform_eval_plans_due ON platform_eval_plans (enabled, paused, next_run_at)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_platform_eval_plans_tenant ON platform_eval_plans (tenant_id, enabled)"
    )

    for statement in (
        "ALTER TABLE platform_eval_jobs ADD COLUMN IF NOT EXISTS plan_id BIGINT",
        "ALTER TABLE platform_eval_jobs ADD COLUMN IF NOT EXISTS trigger_kind VARCHAR(32) NOT NULL DEFAULT 'MANUAL'",
        "ALTER TABLE platform_eval_jobs ADD COLUMN IF NOT EXISTS trigger_key VARCHAR(160)",
        "ALTER TABLE platform_eval_jobs ADD COLUMN IF NOT EXISTS timeout_at TIMESTAMPTZ",
        "ALTER TABLE platform_eval_jobs ADD COLUMN IF NOT EXISTS max_attempts BIGINT NOT NULL DEFAULT 3",
        "ALTER TABLE platform_eval_jobs ADD COLUMN IF NOT EXISTS cancelled_by BIGINT",
        "ALTER TABLE platform_eval_jobs ADD COLUMN IF NOT EXISTS token_budget BIGINT",
        "ALTER TABLE platform_eval_jobs ADD COLUMN IF NOT EXISTS cost_budget NUMERIC(18, 8)",
        "ALTER TABLE platform_eval_jobs ADD COLUMN IF NOT EXISTS estimated_usage JSONB NOT NULL DEFAULT '{}'::jsonb",
        "ALTER TABLE platform_eval_jobs ADD COLUMN IF NOT EXISTS actual_usage JSONB NOT NULL DEFAULT '{}'::jsonb",
        "CREATE INDEX IF NOT EXISTS ix_platform_eval_jobs_plan_id ON platform_eval_jobs (plan_id)",
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_platform_eval_job_plan_trigger
        ON platform_eval_jobs (plan_id, trigger_key)
        WHERE plan_id IS NOT NULL AND trigger_key IS NOT NULL
        """,
        "ALTER TABLE platform_eval_regression_cases ADD COLUMN IF NOT EXISTS source_kind VARCHAR(32) NOT NULL DEFAULT 'MANUAL'",
        "ALTER TABLE platform_eval_regression_cases ADD COLUMN IF NOT EXISTS detection_basis TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE platform_eval_regression_cases ADD COLUMN IF NOT EXISTS suspected_stage VARCHAR(64)",
        "ALTER TABLE platform_eval_regression_cases ADD COLUMN IF NOT EXISTS expected_origin VARCHAR(16) NOT NULL DEFAULT 'EMPTY'",
        "ALTER TABLE platform_eval_regression_cases ADD COLUMN IF NOT EXISTS occurrence_count BIGINT NOT NULL DEFAULT 1",
        "ALTER TABLE platform_eval_regression_cases ADD COLUMN IF NOT EXISTS fingerprint VARCHAR(160)",
        "ALTER TABLE platform_eval_regression_cases ADD COLUMN IF NOT EXISTS dataset_version_id BIGINT",
        "ALTER TABLE platform_eval_regression_cases ADD COLUMN IF NOT EXISTS source_run_id VARCHAR(64)",
        "ALTER TABLE platform_eval_regression_cases ADD COLUMN IF NOT EXISTS security_event_id BIGINT",
        "ALTER TABLE platform_eval_regression_cases ADD COLUMN IF NOT EXISTS promoted_at TIMESTAMPTZ",
        "CREATE INDEX IF NOT EXISTS ix_platform_eval_regression_fingerprint ON platform_eval_regression_cases (fingerprint)",
    ):
        op.execute(statement)

    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'ck_platform_eval_regression_expected_origin'
            ) THEN
                ALTER TABLE platform_eval_regression_cases
                    ADD CONSTRAINT ck_platform_eval_regression_expected_origin
                    CHECK (expected_origin IN ('EMPTY','HUMAN','LLM_ASSIST'));
            END IF;
        END $$
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS platform_quality_gate_policies (
            id BIGSERIAL PRIMARY KEY,
            name VARCHAR(128) NOT NULL,
            version BIGINT NOT NULL DEFAULT 1,
            target_type VARCHAR(16) NOT NULL DEFAULT 'BOTH',
            rules JSONB NOT NULL DEFAULT '{}'::jsonb,
            allow_waiver BOOLEAN NOT NULL DEFAULT TRUE,
            security_must_pass BOOLEAN NOT NULL DEFAULT TRUE,
            created_by BIGINT NOT NULL DEFAULT 0,
            created_at TIMESTAMPTZ DEFAULT now(),
            CONSTRAINT uq_platform_gate_policy_version UNIQUE (name, version),
            CONSTRAINT ck_platform_gate_policy_target CHECK (target_type IN ('AGENT','RAG','BOTH'))
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS platform_quality_gate_results (
            id BIGSERIAL PRIMARY KEY,
            policy_id BIGINT REFERENCES platform_quality_gate_policies(id) ON DELETE SET NULL,
            policy_version BIGINT NOT NULL DEFAULT 1,
            policy_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
            tenant_id BIGINT NOT NULL,
            baseline_job_id BIGINT,
            candidate_job_id BIGINT NOT NULL REFERENCES platform_eval_jobs(id) ON DELETE RESTRICT,
            status VARCHAR(16) NOT NULL,
            metrics JSONB NOT NULL DEFAULT '{}'::jsonb,
            failed_rules JSONB NOT NULL DEFAULT '[]'::jsonb,
            key_failures JSONB NOT NULL DEFAULT '[]'::jsonb,
            reason TEXT NOT NULL DEFAULT '',
            created_at TIMESTAMPTZ DEFAULT now(),
            CONSTRAINT ck_platform_gate_result_status CHECK (status IN ('PASSED','FAILED','INCONCLUSIVE'))
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_platform_gate_results_candidate ON platform_quality_gate_results (candidate_job_id, created_at)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_platform_gate_results_tenant ON platform_quality_gate_results (tenant_id, created_at)"
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS platform_release_assessments (
            id BIGSERIAL PRIMARY KEY,
            name VARCHAR(160) NOT NULL,
            candidate_label VARCHAR(160) NOT NULL DEFAULT '',
            plan_id BIGINT,
            target_id BIGINT,
            tenant_id BIGINT NOT NULL,
            baseline_job_id BIGINT,
            candidate_job_id BIGINT,
            gate_result_id BIGINT,
            status VARCHAR(16) NOT NULL DEFAULT 'DRAFT',
            decision_reason TEXT,
            decided_by BIGINT,
            decided_at TIMESTAMPTZ,
            security_blocking BOOLEAN NOT NULL DEFAULT FALSE,
            comparison_id BIGINT,
            extra JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_by BIGINT NOT NULL,
            created_at TIMESTAMPTZ DEFAULT now(),
            updated_at TIMESTAMPTZ DEFAULT now(),
            CONSTRAINT ck_platform_release_status
                CHECK (status IN ('DRAFT','RUNNING','PASSED','FAILED','INCONCLUSIVE','WAIVED','REJECTED'))
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_platform_release_tenant ON platform_release_assessments (tenant_id, created_at)"
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS platform_governance_reports (
            id BIGSERIAL PRIMARY KEY,
            title VARCHAR(200) NOT NULL,
            period_kind VARCHAR(16) NOT NULL,
            window_start TIMESTAMPTZ NOT NULL,
            window_end TIMESTAMPTZ NOT NULL,
            tenant_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
            status VARCHAR(16) NOT NULL DEFAULT 'QUEUED',
            content_markdown TEXT NOT NULL DEFAULT '',
            stats JSONB NOT NULL DEFAULT '{}'::jsonb,
            data_gaps JSONB NOT NULL DEFAULT '[]'::jsonb,
            ai_assisted BOOLEAN NOT NULL DEFAULT FALSE,
            idempotency_key VARCHAR(160) NOT NULL,
            generated_by BIGINT NOT NULL DEFAULT 0,
            error_message TEXT,
            created_at TIMESTAMPTZ DEFAULT now(),
            finished_at TIMESTAMPTZ,
            CONSTRAINT uq_platform_governance_report_key UNIQUE (idempotency_key),
            CONSTRAINT ck_platform_report_period CHECK (period_kind IN ('DAILY','WEEKLY','CUSTOM')),
            CONSTRAINT ck_platform_report_status CHECK (status IN ('QUEUED','RUNNING','SUCCESS','FAILED'))
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_platform_reports_window ON platform_governance_reports (period_kind, window_start)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS platform_governance_reports")
    op.execute("DROP TABLE IF EXISTS platform_release_assessments")
    op.execute("DROP TABLE IF EXISTS platform_quality_gate_results")
    op.execute("DROP TABLE IF EXISTS platform_quality_gate_policies")
    op.execute("DROP INDEX IF EXISTS uq_platform_eval_job_plan_trigger")
    op.execute("DROP TABLE IF EXISTS platform_eval_plans")
