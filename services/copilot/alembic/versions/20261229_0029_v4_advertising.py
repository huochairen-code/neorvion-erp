"""V4：广告作品、方案版本与 ERP 商品快照。

Revision ID: 20261229_0029
Revises: 20261229_0028
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261229_0029"
down_revision: str | None = "20261229_0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "copilot_advertising_projects",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("created_by", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(length=180), nullable=False),
        sa.Column("source_type", sa.String(length=16), nullable=False),
        sa.Column("erp_product_id", sa.BigInteger(), nullable=True),
        sa.Column("erp_sku_id", sa.BigInteger(), nullable=True),
        sa.Column("product_snapshot", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("platform", sa.String(length=24), server_default="CUSTOM", nullable=False),
        sa.Column("market", sa.String(length=32), server_default="US", nullable=False),
        sa.Column("language", sa.String(length=16), server_default="en", nullable=False),
        sa.Column("style", sa.String(length=32), server_default="lifestyle", nullable=False),
        sa.Column("form", sa.String(length=32), server_default="product_ad", nullable=False),
        sa.Column("extra_requirements", sa.Text(), server_default="", nullable=False),
        sa.Column("parameters", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("status", sa.String(length=32), server_default="DRAFT", nullable=False),
        sa.Column("current_revision_id", sa.BigInteger(), nullable=True),
        sa.Column("error_code", sa.String(length=80), nullable=True),
        sa.Column("error_message", sa.String(length=500), nullable=True),
        sa.Column("trace_id", sa.String(length=64), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_copilot_advertising_projects_tenant_id"),
        sa.CheckConstraint("source_type IN ('ERP','MANUAL')", name="ck_copilot_advertising_projects_source"),
        sa.CheckConstraint(
            "status IN ('DRAFT','PLANNING','PLAN_READY','IMAGE_GENERATING','COMPLETED','PARTIAL_SUCCESS','FAILED')",
            name="ck_copilot_advertising_projects_status",
        ),
    )
    op.create_index(
        "ix_copilot_advertising_projects_list",
        "copilot_advertising_projects",
        ["tenant_id", "status", "created_at"],
    )
    op.create_index(
        "ix_copilot_advertising_projects_product",
        "copilot_advertising_projects",
        ["tenant_id", "erp_product_id"],
    )
    op.create_table(
        "copilot_advertising_revisions",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("project_id", sa.BigInteger(), nullable=False),
        sa.Column("revision_index", sa.Integer(), server_default="1", nullable=False),
        sa.Column("plan", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("plan_source", sa.String(length=16), server_default="LLM", nullable=False),
        sa.Column("source_material_ids", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("image_size", sa.String(length=32), server_default="1280*1280", nullable=False),
        sa.Column("image_ratio", sa.String(length=16), server_default="1:1", nullable=False),
        sa.Column("image_n", sa.Integer(), server_default="1", nullable=False),
        sa.Column("prompt_extend", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("watermark", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("creative_task_id", sa.BigInteger(), nullable=True),
        sa.Column("image_client_request_id", sa.String(length=64), nullable=True),
        sa.Column("llm_model", sa.String(length=80), nullable=True),
        sa.Column("llm_usage", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("warnings", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_copilot_advertising_revisions_tenant_id"),
        sa.UniqueConstraint("tenant_id", "project_id", "revision_index", name="uq_copilot_advertising_revisions_index"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "project_id"],
            ["copilot_advertising_projects.tenant_id", "copilot_advertising_projects.id"],
            ondelete="CASCADE",
            name="fk_copilot_advertising_revisions_project",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "creative_task_id"],
            ["copilot_creative_tasks.tenant_id", "copilot_creative_tasks.id"],
            ondelete="SET NULL",
            name="fk_copilot_advertising_revisions_task",
        ),
    )
    op.create_index(
        "ix_copilot_advertising_revisions_project",
        "copilot_advertising_revisions",
        ["tenant_id", "project_id"],
    )
    op.create_index(
        "ix_copilot_advertising_revisions_task",
        "copilot_advertising_revisions",
        ["tenant_id", "creative_task_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_copilot_advertising_revisions_task", table_name="copilot_advertising_revisions")
    op.drop_index("ix_copilot_advertising_revisions_project", table_name="copilot_advertising_revisions")
    op.drop_table("copilot_advertising_revisions")
    op.drop_index("ix_copilot_advertising_projects_product", table_name="copilot_advertising_projects")
    op.drop_index("ix_copilot_advertising_projects_list", table_name="copilot_advertising_projects")
    op.drop_table("copilot_advertising_projects")
