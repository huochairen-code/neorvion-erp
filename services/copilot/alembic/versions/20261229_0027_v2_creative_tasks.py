"""V2：通义万相生图任务、结果关联与审计事件。

Revision ID: 20261229_0027
Revises: 20261229_0026
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261229_0027"
down_revision: str | None = "20261229_0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "copilot_creative_tasks",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("created_by", sa.BigInteger(), nullable=False),
        sa.Column("task_type", sa.String(length=32), server_default="IMAGE_GENERATION", nullable=False),
        sa.Column("entry_point", sa.String(length=32), server_default="IMAGE_PAGE", nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=80), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("negative_prompt", sa.Text(), server_default="", nullable=False),
        sa.Column("parameters", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("provider_task_id", sa.String(length=80), nullable=True),
        sa.Column("provider_request_id", sa.String(length=80), nullable=True),
        sa.Column("status", sa.String(length=32), server_default="PENDING", nullable=False),
        sa.Column("client_request_id", sa.String(length=64), nullable=False),
        sa.Column("trace_id", sa.String(length=64), nullable=True),
        sa.Column("error_code", sa.String(length=80), nullable=True),
        sa.Column("error_message", sa.String(length=500), nullable=True),
        sa.Column("usage", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("lease_owner", sa.String(length=80), nullable=True),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("poll_after", sa.DateTime(timezone=True), nullable=True),
        sa.Column("poll_attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("download_attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_copilot_creative_tasks_tenant_id"),
        sa.UniqueConstraint("tenant_id", "client_request_id", name="uq_copilot_creative_tasks_client_request"),
        sa.CheckConstraint("task_type IN ('IMAGE_GENERATION')", name="ck_copilot_creative_tasks_type"),
        sa.CheckConstraint(
            "status IN ('PENDING','SUBMITTING','RUNNING','IMPORTING','SUCCEEDED',"
            "'PARTIAL_SUCCESS','FAILED','CANCELLED','SUBMISSION_UNKNOWN')",
            name="ck_copilot_creative_tasks_status",
        ),
    )
    op.create_index(
        "ix_copilot_creative_tasks_list",
        "copilot_creative_tasks",
        ["tenant_id", "status", "created_at"],
    )
    op.create_index(
        "ix_copilot_creative_tasks_recover",
        "copilot_creative_tasks",
        ["status", "poll_after", "lease_until"],
    )
    op.create_index(
        "ix_copilot_creative_tasks_provider",
        "copilot_creative_tasks",
        ["tenant_id", "provider_task_id"],
    )

    op.create_table(
        "copilot_creative_task_results",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("task_id", sa.BigInteger(), nullable=False),
        sa.Column("material_id", sa.BigInteger(), nullable=False),
        sa.Column("output_index", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "task_id"],
            ["copilot_creative_tasks.tenant_id", "copilot_creative_tasks.id"],
            ondelete="CASCADE",
            name="fk_copilot_creative_task_results_task",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "material_id"],
            ["copilot_materials.tenant_id", "copilot_materials.id"],
            ondelete="RESTRICT",
            name="fk_copilot_creative_task_results_material",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_copilot_creative_task_results_tenant_id"),
        sa.UniqueConstraint("tenant_id", "task_id", "output_index", name="uq_copilot_creative_task_results_output"),
    )
    op.create_index(
        "ix_copilot_creative_task_results_task",
        "copilot_creative_task_results",
        ["tenant_id", "task_id"],
    )
    op.create_index(
        "ix_copilot_creative_task_results_material",
        "copilot_creative_task_results",
        ["tenant_id", "material_id"],
    )

    op.create_table(
        "copilot_creative_task_events",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("task_id", sa.BigInteger(), nullable=False),
        sa.Column("event_type", sa.String(length=48), nullable=False),
        sa.Column("detail", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "task_id"],
            ["copilot_creative_tasks.tenant_id", "copilot_creative_tasks.id"],
            ondelete="CASCADE",
            name="fk_copilot_creative_task_events_task",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_copilot_creative_task_events_tenant_id"),
    )
    op.create_index(
        "ix_copilot_creative_task_events_task",
        "copilot_creative_task_events",
        ["tenant_id", "task_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_copilot_creative_task_events_task", table_name="copilot_creative_task_events")
    op.drop_table("copilot_creative_task_events")
    op.drop_index("ix_copilot_creative_task_results_material", table_name="copilot_creative_task_results")
    op.drop_index("ix_copilot_creative_task_results_task", table_name="copilot_creative_task_results")
    op.drop_table("copilot_creative_task_results")
    op.drop_index("ix_copilot_creative_tasks_provider", table_name="copilot_creative_tasks")
    op.drop_index("ix_copilot_creative_tasks_recover", table_name="copilot_creative_tasks")
    op.drop_index("ix_copilot_creative_tasks_list", table_name="copilot_creative_tasks")
    op.drop_table("copilot_creative_tasks")
