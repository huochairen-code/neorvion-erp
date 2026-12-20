"""Platform V2 tables and reliability columns.

Revision ID: 20261220_0002
Revises: 20261217_0001
"""

from collections.abc import Sequence

from alembic import op
from sqlalchemy import inspect

from app.models import Base

revision: str = "20261220_0002"
down_revision: str | None = "20261217_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    existing = set(inspector.get_table_names())
    Base.metadata.create_all(bind)
    columns = {
        table: {column["name"] for column in inspector.get_columns(table)}
        for table in inspector.get_table_names()
    }
    statements = [
        "ALTER TABLE platform_sync_cursors ALTER COLUMN cursor_value TYPE TEXT",
        "ALTER TABLE platform_sync_cursors ADD COLUMN IF NOT EXISTS cursor_kind VARCHAR(32) NOT NULL DEFAULT 'id'",
        "ALTER TABLE platform_sync_cursors ADD COLUMN IF NOT EXISTS last_source_updated_at TIMESTAMPTZ",
        "ALTER TABLE platform_sync_cursors ADD COLUMN IF NOT EXISTS last_item_count BIGINT NOT NULL DEFAULT 0",
        "ALTER TABLE platform_sync_cursors ADD COLUMN IF NOT EXISTS lag_seconds BIGINT",
        "ALTER TABLE platform_sync_cursors ADD COLUMN IF NOT EXISTS overlap_seconds BIGINT NOT NULL DEFAULT 30",
        "ALTER TABLE platform_sync_jobs ADD COLUMN IF NOT EXISTS attempt BIGINT NOT NULL DEFAULT 0",
        "ALTER TABLE platform_sync_jobs ADD COLUMN IF NOT EXISTS max_attempts BIGINT NOT NULL DEFAULT 3",
        "ALTER TABLE platform_sync_jobs ADD COLUMN IF NOT EXISTS worker_id VARCHAR(64)",
        "ALTER TABLE platform_sync_jobs ADD COLUMN IF NOT EXISTS lease_until TIMESTAMPTZ",
        "ALTER TABLE platform_sync_jobs ADD COLUMN IF NOT EXISTS last_heartbeat_at TIMESTAMPTZ",
        "ALTER TABLE platform_sync_jobs ADD COLUMN IF NOT EXISTS timeout_at TIMESTAMPTZ",
        "ALTER TABLE platform_runtime_events ADD COLUMN IF NOT EXISTS conversation_id VARCHAR(64)",
        "ALTER TABLE platform_runtime_events ADD COLUMN IF NOT EXISTS operation_name VARCHAR(128)",
        "ALTER TABLE platform_runtime_events ADD COLUMN IF NOT EXISTS duration_ms BIGINT",
        "ALTER TABLE platform_runtime_events ADD COLUMN IF NOT EXISTS status VARCHAR(32)",
        "ALTER TABLE platform_runtime_events ADD COLUMN IF NOT EXISTS span_id VARCHAR(128)",
        "ALTER TABLE platform_runtime_events ADD COLUMN IF NOT EXISTS parent_span_id VARCHAR(128)",
        "ALTER TABLE platform_runtime_events ADD COLUMN IF NOT EXISTS source_updated_at TIMESTAMPTZ",
        "ALTER TABLE platform_eval_jobs ADD COLUMN IF NOT EXISTS config_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb",
        "ALTER TABLE platform_eval_jobs ADD COLUMN IF NOT EXISTS dataset_content_hash VARCHAR(128)",
        "ALTER TABLE platform_eval_jobs ADD COLUMN IF NOT EXISTS gate_status VARCHAR(16) NOT NULL DEFAULT 'PENDING'",
        "ALTER TABLE platform_eval_jobs ADD COLUMN IF NOT EXISTS gate_detail JSONB NOT NULL DEFAULT '{}'::jsonb",
        "ALTER TABLE platform_eval_jobs ADD COLUMN IF NOT EXISTS attempt BIGINT NOT NULL DEFAULT 0",
        "ALTER TABLE platform_eval_jobs ADD COLUMN IF NOT EXISTS worker_id VARCHAR(64)",
        "ALTER TABLE platform_eval_jobs ADD COLUMN IF NOT EXISTS lease_until TIMESTAMPTZ",
        "ALTER TABLE platform_eval_jobs ADD COLUMN IF NOT EXISTS last_heartbeat_at TIMESTAMPTZ",
        "ALTER TABLE platform_eval_case_results ADD COLUMN IF NOT EXISTS attribution_code VARCHAR(64) NOT NULL DEFAULT 'UNKNOWN'",
        "ALTER TABLE platform_eval_case_results ADD COLUMN IF NOT EXISTS attribution_source VARCHAR(16) NOT NULL DEFAULT 'AUTO'",
        "ALTER TABLE platform_eval_case_results ADD COLUMN IF NOT EXISTS trace_id VARCHAR(128)",
        "ALTER TABLE platform_risk_rules ADD COLUMN IF NOT EXISTS last_run_at TIMESTAMPTZ",
        "ALTER TABLE platform_risk_rules ADD COLUMN IF NOT EXISTS last_run_status VARCHAR(16)",
        "ALTER TABLE platform_risk_rules ADD COLUMN IF NOT EXISTS last_match_count BIGINT NOT NULL DEFAULT 0",
        "ALTER TABLE platform_security_events ADD COLUMN IF NOT EXISTS fingerprint VARCHAR(160)",
        "ALTER TABLE platform_security_events ADD COLUMN IF NOT EXISTS occurrence_count BIGINT NOT NULL DEFAULT 1",
        "ALTER TABLE platform_security_events ADD COLUMN IF NOT EXISTS first_seen_at TIMESTAMPTZ",
        "ALTER TABLE platform_security_events ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMPTZ",
        "ALTER TABLE platform_security_events ADD COLUMN IF NOT EXISTS cooldown_until TIMESTAMPTZ",
        "ALTER TABLE platform_security_events ADD COLUMN IF NOT EXISTS recovered_at TIMESTAMPTZ",
    ]
    for statement in statements:
        op.execute(statement)
    _ = existing
    _ = columns


def downgrade() -> None:
    bind = op.get_bind()
    for table in (
        "platform_risk_alerts",
        "platform_spans",
        "platform_traces",
        "platform_eval_regression_cases",
        "platform_eval_comparisons",
    ):
        if table in inspect(bind).get_table_names():
            op.drop_table(table)
