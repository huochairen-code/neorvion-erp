"""Platform V6：真实评测引擎字段与评估器结果。

Revision ID: 20261226_0006
Revises: 20261225_0005
"""

from collections.abc import Sequence

revision: str = "20261226_0006"
down_revision: str | None = "20261225_0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DDL = """
ALTER TABLE platform_eval_jobs
    ADD COLUMN IF NOT EXISTS coverage_scope VARCHAR(32) NOT NULL DEFAULT 'SOURCE',
    ADD COLUMN IF NOT EXISTS result_class VARCHAR(32) NOT NULL DEFAULT 'PENDING',
    ADD COLUMN IF NOT EXISTS engine_report JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS evaluator_versions JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS traffic_mark VARCHAR(32) NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS replay_of_job_id BIGINT;
ALTER TABLE platform_eval_case_results
    ADD COLUMN IF NOT EXISTS failure_class VARCHAR(32) NOT NULL DEFAULT 'NONE',
    ADD COLUMN IF NOT EXISTS hard_failed BOOLEAN NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS dimension_scores JSONB NOT NULL DEFAULT '{}'::jsonb;
CREATE TABLE IF NOT EXISTS platform_eval_evaluator_results (
    id BIGSERIAL PRIMARY KEY,
    job_id BIGINT NOT NULL REFERENCES platform_eval_jobs(id) ON DELETE CASCADE,
    case_result_id BIGINT NOT NULL REFERENCES platform_eval_case_results(id) ON DELETE CASCADE,
    evaluator_key VARCHAR(64) NOT NULL,
    evaluator_type VARCHAR(32) NOT NULL,
    rule_version VARCHAR(64) NOT NULL DEFAULT '',
    status VARCHAR(16) NOT NULL,
    score NUMERIC(8, 5),
    threshold NUMERIC(8, 5),
    reason TEXT,
    evidence_refs JSONB NOT NULL DEFAULT '{}'::jsonb,
    extra JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_platform_eval_evaluator UNIQUE (job_id, case_result_id, evaluator_key),
    CONSTRAINT ck_platform_eval_evaluator_status CHECK (status IN ('PASS','FAIL','SKIPPED','ERROR'))
);
CREATE INDEX IF NOT EXISTS ix_platform_eval_evaluator_job
    ON platform_eval_evaluator_results (job_id, status);
"""


def upgrade() -> None:
    from alembic import op

    op.execute(DDL)


def downgrade() -> None:
    from alembic import op

    op.execute("DROP TABLE IF EXISTS platform_eval_evaluator_results")
    op.execute(
        "ALTER TABLE platform_eval_jobs DROP COLUMN IF EXISTS coverage_scope, "
        "DROP COLUMN IF EXISTS result_class, DROP COLUMN IF EXISTS engine_report, "
        "DROP COLUMN IF EXISTS evaluator_versions, DROP COLUMN IF EXISTS traffic_mark, "
        "DROP COLUMN IF EXISTS replay_of_job_id"
    )
    op.execute(
        "ALTER TABLE platform_eval_case_results DROP COLUMN IF EXISTS failure_class, "
        "DROP COLUMN IF EXISTS hard_failed, DROP COLUMN IF EXISTS dimension_scores"
    )
