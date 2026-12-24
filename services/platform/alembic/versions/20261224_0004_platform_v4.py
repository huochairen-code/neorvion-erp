"""Platform V4：OTel 关联字段。Trace 明细仍由 Jaeger 保存。

Revision ID: 20261224_0004
Revises: 20261220_0003
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20261224_0004"
down_revision: str | None = "20261220_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE platform_traces ADD COLUMN IF NOT EXISTS otel_trace_id VARCHAR(32)")
    op.execute("ALTER TABLE platform_traces ADD COLUMN IF NOT EXISTS request_type VARCHAR(32)")
    op.execute("ALTER TABLE platform_traces ADD COLUMN IF NOT EXISTS execution_source VARCHAR(32)")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_platform_traces_otel ON platform_traces (otel_trace_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_platform_traces_type_time ON platform_traces (request_type, started_at)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_platform_traces_type_time")
    op.execute("DROP INDEX IF EXISTS ix_platform_traces_otel")
    op.execute("ALTER TABLE platform_traces DROP COLUMN IF EXISTS execution_source")
    op.execute("ALTER TABLE platform_traces DROP COLUMN IF EXISTS request_type")
    op.execute("ALTER TABLE platform_traces DROP COLUMN IF EXISTS otel_trace_id")
