"""V3：图片编辑任务类型、参考图输入与素材派生追踪。

Revision ID: 20261229_0028
Revises: 20261229_0027
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261229_0028"
down_revision: str | None = "20261229_0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("ck_copilot_creative_tasks_type", "copilot_creative_tasks", type_="check")
    op.create_check_constraint(
        "ck_copilot_creative_tasks_type",
        "copilot_creative_tasks",
        "task_type IN ('IMAGE_GENERATION','IMAGE_EDIT')",
    )
    op.create_table(
        "copilot_creative_task_inputs",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("task_id", sa.BigInteger(), nullable=False),
        sa.Column("material_id", sa.BigInteger(), nullable=False),
        sa.Column("input_index", sa.Integer(), nullable=False),
        sa.Column("input_role", sa.String(length=24), server_default="PRIMARY", nullable=False),
        sa.Column("material_checksum", sa.String(length=64), nullable=False),
        sa.Column("converted", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_copilot_creative_task_inputs_tenant_id"),
        sa.UniqueConstraint("tenant_id", "task_id", "input_index", name="uq_copilot_creative_task_inputs_index"),
        sa.CheckConstraint("input_role IN ('PRIMARY','REFERENCE')", name="ck_copilot_creative_task_inputs_role"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "task_id"],
            ["copilot_creative_tasks.tenant_id", "copilot_creative_tasks.id"],
            ondelete="CASCADE",
            name="fk_copilot_creative_task_inputs_task",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "material_id"],
            ["copilot_materials.tenant_id", "copilot_materials.id"],
            ondelete="RESTRICT",
            name="fk_copilot_creative_task_inputs_material",
        ),
    )
    op.create_index(
        "ix_copilot_creative_task_inputs_task",
        "copilot_creative_task_inputs",
        ["tenant_id", "task_id"],
    )
    op.create_index(
        "ix_copilot_creative_task_inputs_material",
        "copilot_creative_task_inputs",
        ["tenant_id", "material_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_copilot_creative_task_inputs_material", table_name="copilot_creative_task_inputs")
    op.drop_index("ix_copilot_creative_task_inputs_task", table_name="copilot_creative_task_inputs")
    op.drop_table("copilot_creative_task_inputs")
    op.drop_constraint("ck_copilot_creative_tasks_type", "copilot_creative_tasks", type_="check")
    op.create_check_constraint(
        "ck_copilot_creative_tasks_type",
        "copilot_creative_tasks",
        "task_type IN ('IMAGE_GENERATION')",
    )
