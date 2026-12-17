"""V18：任务级历史摘要与上下文快照。

Revision ID: 20261217_0022
Revises: 20261216_0021

摘要不删除或改写 copilot_messages 原文。快照只存来源与预算，不含完整 Prompt 或凭证。

失败策略：约束创建失败时整次 migration 回滚。
回滚：删除本版新增表；不删除历史消息或业务 Task。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261217_0022"
down_revision: str | None = "20261216_0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "copilot_task_summaries",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("conversation_id", sa.BigInteger(), nullable=False),
        sa.Column("business_task_id", sa.BigInteger(), nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("status", sa.String(length=16), server_default="GENERATING", nullable=False),
        sa.Column("content", sa.Text(), server_default="", nullable=False),
        sa.Column("covered_through_message_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "source_message_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("model_name", sa.String(length=64), nullable=True),
        sa.Column("error_code", sa.Integer(), nullable=True),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('READY','GENERATING','FAILED')", name="ck_copilot_task_summaries_status"),
        sa.CheckConstraint("version >= 1", name="ck_copilot_task_summaries_version"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_copilot_task_summaries_tenant_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "business_task_id",
            "version",
            name="uq_copilot_task_summaries_task_version",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id", "conversation_id"],
            [
                "copilot_conversations.tenant_id",
                "copilot_conversations.user_id",
                "copilot_conversations.id",
            ],
            ondelete="CASCADE",
            name="fk_copilot_task_summaries_conversation_owner",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id", "conversation_id", "business_task_id"],
            [
                "copilot_business_tasks.tenant_id",
                "copilot_business_tasks.user_id",
                "copilot_business_tasks.conversation_id",
                "copilot_business_tasks.id",
            ],
            ondelete="CASCADE",
            name="fk_copilot_task_summaries_task",
        ),
    )
    op.create_index(
        "ix_copilot_task_summaries_task",
        "copilot_task_summaries",
        ["tenant_id", "business_task_id", "version"],
    )
    op.create_index(
        "ix_copilot_task_summaries_tenant_id",
        "copilot_task_summaries",
        ["tenant_id"],
    )
    op.create_index(
        "uq_copilot_task_summaries_generating",
        "copilot_task_summaries",
        ["tenant_id", "business_task_id"],
        unique=True,
        postgresql_where=sa.text("status = 'GENERATING'"),
    )

    op.create_table(
        "copilot_context_snapshots",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("conversation_id", sa.BigInteger(), nullable=False),
        sa.Column("message_id", sa.BigInteger(), nullable=False),
        sa.Column("agent_run_id", sa.BigInteger(), nullable=True),
        sa.Column("business_task_id", sa.BigInteger(), nullable=True),
        sa.Column("schema_version", sa.String(length=16), server_default="v18", nullable=False),
        sa.Column("stage", sa.String(length=24), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "stage IN ('resolver_seed','execution','agent_round')",
            name="ck_copilot_context_snapshots_stage",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_copilot_context_snapshots_tenant_id"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id", "conversation_id"],
            [
                "copilot_conversations.tenant_id",
                "copilot_conversations.user_id",
                "copilot_conversations.id",
            ],
            ondelete="CASCADE",
            name="fk_copilot_context_snapshots_conversation_owner",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id", "conversation_id", "message_id"],
            [
                "copilot_messages.tenant_id",
                "copilot_messages.user_id",
                "copilot_messages.conversation_id",
                "copilot_messages.id",
            ],
            ondelete="CASCADE",
            name="fk_copilot_context_snapshots_message",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id", "conversation_id", "business_task_id"],
            [
                "copilot_business_tasks.tenant_id",
                "copilot_business_tasks.user_id",
                "copilot_business_tasks.conversation_id",
                "copilot_business_tasks.id",
            ],
            ondelete="SET NULL",
            name="fk_copilot_context_snapshots_task",
        ),
    )
    op.create_index(
        "ix_copilot_context_snapshots_message",
        "copilot_context_snapshots",
        ["tenant_id", "message_id", "created_at"],
    )
    op.create_index("ix_copilot_context_snapshots_expiry", "copilot_context_snapshots", ["expires_at"])
    op.create_index(
        "ix_copilot_context_snapshots_task",
        "copilot_context_snapshots",
        ["tenant_id", "business_task_id", "created_at"],
    )
    op.create_index(
        "ix_copilot_context_snapshots_tenant_id",
        "copilot_context_snapshots",
        ["tenant_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_copilot_context_snapshots_tenant_id", table_name="copilot_context_snapshots")
    op.drop_index("ix_copilot_context_snapshots_task", table_name="copilot_context_snapshots")
    op.drop_index("ix_copilot_context_snapshots_expiry", table_name="copilot_context_snapshots")
    op.drop_index("ix_copilot_context_snapshots_message", table_name="copilot_context_snapshots")
    op.drop_table("copilot_context_snapshots")
    op.drop_index("uq_copilot_task_summaries_generating", table_name="copilot_task_summaries")
    op.drop_index("ix_copilot_task_summaries_tenant_id", table_name="copilot_task_summaries")
    op.drop_index("ix_copilot_task_summaries_task", table_name="copilot_task_summaries")
    op.drop_table("copilot_task_summaries")
