"""Platform V5：AI 数据治理表。

Revision ID: 20261225_0005
Revises: 20261224_0004
"""

from collections.abc import Sequence

revision: str = "20261225_0005"
down_revision: str | None = "20261224_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DDL = """
CREATE TABLE IF NOT EXISTS platform_ai_feedbacks (
    id BIGSERIAL PRIMARY KEY,
    source_service VARCHAR(32) NOT NULL,
    tenant_id BIGINT NOT NULL,
    source_feedback_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    conversation_id BIGINT,
    message_id BIGINT,
    task_id VARCHAR(64),
    run_id VARCHAR(64),
    trace_id VARCHAR(128),
    rating VARCHAR(8) NOT NULL,
    reason VARCHAR(32),
    comment TEXT NOT NULL DEFAULT '',
    expected_answer TEXT NOT NULL DEFAULT '',
    user_question TEXT NOT NULL DEFAULT '',
    assistant_answer TEXT NOT NULL DEFAULT '',
    evidence JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_platform_ai_feedback UNIQUE (source_service, tenant_id, source_feedback_id),
    CONSTRAINT ck_platform_ai_feedback_rating CHECK (rating IN ('UP','DOWN'))
);
CREATE INDEX IF NOT EXISTS ix_platform_ai_feedbacks_tenant ON platform_ai_feedbacks (tenant_id, created_at);
CREATE INDEX IF NOT EXISTS ix_platform_ai_feedbacks_rating ON platform_ai_feedbacks (rating, reason);

CREATE TABLE IF NOT EXISTS platform_governance_samples (
    id BIGSERIAL PRIMARY KEY,
    tenant_id BIGINT NOT NULL,
    source_service VARCHAR(32) NOT NULL,
    source_kind VARCHAR(32) NOT NULL,
    sample_kind VARCHAR(16) NOT NULL DEFAULT 'COPILOT',
    source_key VARCHAR(220) NOT NULL,
    source_record_id VARCHAR(96) NOT NULL DEFAULT '',
    status VARCHAR(24) NOT NULL DEFAULT 'COLLECTED',
    lock_version INTEGER NOT NULL DEFAULT 1,
    user_question TEXT NOT NULL DEFAULT '',
    actual_answer TEXT NOT NULL DEFAULT '',
    original_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
    cleaned_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
    evidence_refs JSONB NOT NULL DEFAULT '{}'::jsonb,
    quality_issues JSONB NOT NULL DEFAULT '[]'::jsonb,
    content_hash VARCHAR(64),
    duplicate_of_id BIGINT,
    contains_dynamic_facts BOOLEAN NOT NULL DEFAULT false,
    redaction_failed BOOLEAN NOT NULL DEFAULT false,
    clean_rule_version VARCHAR(32),
    assigned_to BIGINT,
    last_error TEXT,
    feedback_id BIGINT,
    trace_id VARCHAR(128),
    run_id VARCHAR(64),
    created_by BIGINT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_platform_governance_sample_source UNIQUE (source_key),
    CONSTRAINT ck_platform_sample_status CHECK (status IN (
        'COLLECTED','CLEANING','CLEAN_FAILED','INVALID','PENDING_LABEL',
        'LABELED','PENDING_REVIEW','REJECTED','APPROVED','PUBLISHED','ARCHIVED'
    )),
    CONSTRAINT ck_platform_sample_source CHECK (source_kind IN (
        'USER_FEEDBACK','AGENT_FAILURE','TOOL_FAILURE','RAG_QUALITY',
        'EVAL_FAILURE','TRACE_MANUAL','MANUAL_IMPORT'
    )),
    CONSTRAINT ck_platform_sample_kind CHECK (sample_kind IN ('COPILOT','RAG','MIXED'))
);
CREATE INDEX IF NOT EXISTS ix_platform_samples_status ON platform_governance_samples (status, created_at);
CREATE INDEX IF NOT EXISTS ix_platform_samples_tenant ON platform_governance_samples (tenant_id, source_service, created_at);
CREATE INDEX IF NOT EXISTS ix_platform_samples_hash ON platform_governance_samples (content_hash);

CREATE TABLE IF NOT EXISTS platform_sample_clean_jobs (
    id BIGSERIAL PRIMARY KEY,
    sample_id BIGINT NOT NULL REFERENCES platform_governance_samples(id) ON DELETE CASCADE,
    tenant_id BIGINT NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'QUEUED',
    attempt INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    worker_id VARCHAR(64),
    lease_until TIMESTAMPTZ,
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    CONSTRAINT ck_platform_clean_job_status CHECK (status IN ('QUEUED','RUNNING','SUCCESS','FAILED'))
);
CREATE INDEX IF NOT EXISTS ix_platform_clean_jobs_status ON platform_sample_clean_jobs (status, lease_until);

CREATE TABLE IF NOT EXISTS platform_sample_clean_runs (
    id BIGSERIAL PRIMARY KEY,
    sample_id BIGINT NOT NULL REFERENCES platform_governance_samples(id) ON DELETE CASCADE,
    job_id BIGINT,
    rule_version VARCHAR(32) NOT NULL,
    result VARCHAR(24) NOT NULL,
    issues JSONB NOT NULL DEFAULT '[]'::jsonb,
    cleaned_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
    reject_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_platform_clean_runs_sample ON platform_sample_clean_runs (sample_id, created_at);

CREATE TABLE IF NOT EXISTS platform_sample_annotations (
    id BIGSERIAL PRIMARY KEY,
    sample_id BIGINT NOT NULL REFERENCES platform_governance_samples(id) ON DELETE CASCADE,
    origin VARCHAR(16) NOT NULL DEFAULT 'HUMAN',
    confirmed BOOLEAN NOT NULL DEFAULT false,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    actor_user_id BIGINT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_platform_annotation_origin CHECK (origin IN ('HUMAN','RULE_ASSIST','LLM_ASSIST'))
);
CREATE INDEX IF NOT EXISTS ix_platform_annotations_sample ON platform_sample_annotations (sample_id, created_at);

CREATE TABLE IF NOT EXISTS platform_sample_reviews (
    id BIGSERIAL PRIMARY KEY,
    sample_id BIGINT NOT NULL REFERENCES platform_governance_samples(id) ON DELETE CASCADE,
    decision VARCHAR(16) NOT NULL,
    comment TEXT NOT NULL DEFAULT '',
    actor_user_id BIGINT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_platform_review_decision CHECK (decision IN ('APPROVE','REJECT','RELABEL','ARCHIVE'))
);
CREATE INDEX IF NOT EXISTS ix_platform_reviews_sample ON platform_sample_reviews (sample_id, created_at);

CREATE TABLE IF NOT EXISTS platform_sample_publications (
    id BIGSERIAL PRIMARY KEY,
    sample_id BIGINT NOT NULL REFERENCES platform_governance_samples(id) ON DELETE RESTRICT,
    tenant_id BIGINT NOT NULL,
    target_id BIGINT NOT NULL,
    source_service VARCHAR(32) NOT NULL,
    source_dataset_id BIGINT NOT NULL,
    source_case_id VARCHAR(96) NOT NULL,
    source_dataset_version BIGINT,
    frozen BOOLEAN NOT NULL DEFAULT false,
    actor_user_id BIGINT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_platform_sample_publication UNIQUE (sample_id, target_id)
);
CREATE INDEX IF NOT EXISTS ix_platform_publications_sample ON platform_sample_publications (sample_id);
"""


def upgrade() -> None:
    from alembic import op

    op.execute(DDL)


def downgrade() -> None:
    from alembic import op

    op.execute("DROP TABLE IF EXISTS platform_sample_publications")
    op.execute("DROP TABLE IF EXISTS platform_sample_reviews")
    op.execute("DROP TABLE IF EXISTS platform_sample_annotations")
    op.execute("DROP TABLE IF EXISTS platform_sample_clean_runs")
    op.execute("DROP TABLE IF EXISTS platform_sample_clean_jobs")
    op.execute("DROP TABLE IF EXISTS platform_governance_samples")
    op.execute("DROP TABLE IF EXISTS platform_ai_feedbacks")
