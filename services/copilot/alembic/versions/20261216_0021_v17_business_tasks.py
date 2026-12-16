"""V17：业务 Task 表及消息/Run/Pending/意图槽的任务归属。

Revision ID: 20261216_0021
Revises: 20261210_0020

表名使用 copilot_business_tasks，避免与 AgentTaskRun.task_id（Run 内专业子任务）混淆。
历史消息、Pending、IntentContext、AgentRun 的 business_task_id 允许为空；不回填、不猜测归属。

升级前只读审计（不得擅自删除或改租户）：

    SELECT COUNT(*) FROM copilot_messages WHERE 1=1;
    SELECT COUNT(*) FROM copilot_pending_skill_invocations WHERE status = 'COLLECTING_INPUT';
    SELECT COUNT(*) FROM copilot_intent_contexts WHERE status = 'COLLECTING';
    SELECT tenant_id, user_id, conversation_id, COUNT(*)
    FROM copilot_pending_skill_invocations
    WHERE status = 'COLLECTING_INPUT'
    GROUP BY 1, 2, 3
    HAVING COUNT(*) > 1;

失败策略：约束创建失败时整次 migration 回滚。
回滚：downgrade 删除本版新增列、约束和表；不删除历史消息。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261216_0021"
down_revision: str | None = "20261210_0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_copilot_messages_owner_id",
        "copilot_messages",
        ["tenant_id", "user_id", "conversation_id", "id"],
    )
    op.create_table(
        "copilot_business_tasks",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("conversation_id", sa.BigInteger(), nullable=False),
        sa.Column("origin_message_id", sa.BigInteger(), nullable=True),
        sa.Column("status", sa.String(length=24), server_default="ACTIVE", nullable=False),
        sa.Column("goal", sa.Text(), server_default="", nullable=False),
        sa.Column("task_type", sa.String(length=64), server_default="generic", nullable=False),
        sa.Column(
            "confirmed_params",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "missing_params",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "entity_refs",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "constraints",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_agent_run_id", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_copilot_business_tasks_tenant_id"),
        sa.UniqueConstraint(
            "tenant_id", "conversation_id", "id", name="uq_copilot_business_tasks_conversation_id"
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "user_id",
            "conversation_id",
            "id",
            name="uq_copilot_business_tasks_owner_id",
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE','WAITING_INPUT','SUSPENDED','COMPLETED','CANCELLED','EXPIRED')",
            name="ck_copilot_business_tasks_status",
        ),
        sa.CheckConstraint("version >= 1", name="ck_copilot_business_tasks_version"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id", "conversation_id"],
            [
                "copilot_conversations.tenant_id",
                "copilot_conversations.user_id",
                "copilot_conversations.id",
            ],
            ondelete="CASCADE",
            name="fk_copilot_business_tasks_conversation_owner",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id", "conversation_id", "origin_message_id"],
            [
                "copilot_messages.tenant_id",
                "copilot_messages.user_id",
                "copilot_messages.conversation_id",
                "copilot_messages.id",
            ],
            ondelete="RESTRICT",
            name="fk_copilot_business_tasks_origin_message",
        ),
    )
    op.create_index(
        "ix_copilot_business_tasks_owner_updated",
        "copilot_business_tasks",
        ["tenant_id", "user_id", "conversation_id", "updated_at"],
    )
    op.create_index(
        "ix_copilot_business_tasks_status",
        "copilot_business_tasks",
        ["tenant_id", "user_id", "conversation_id", "status"],
    )
    op.create_index(
        "ix_copilot_business_tasks_expiry",
        "copilot_business_tasks",
        ["status", "expires_at"],
    )
    op.create_index(
        "ix_copilot_business_tasks_tenant_id",
        "copilot_business_tasks",
        ["tenant_id"],
    )

    op.add_column("copilot_conversations", sa.Column("active_task_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        "fk_copilot_conversations_active_task",
        "copilot_conversations",
        "copilot_business_tasks",
        ["tenant_id", "user_id", "id", "active_task_id"],
        ["tenant_id", "user_id", "conversation_id", "id"],
        ondelete="SET NULL",
    )

    op.add_column("copilot_messages", sa.Column("business_task_id", sa.BigInteger(), nullable=True))
    op.create_index(
        "ix_copilot_messages_business_task",
        "copilot_messages",
        ["tenant_id", "conversation_id", "business_task_id", "id"],
    )
    op.create_foreign_key(
        "fk_copilot_messages_business_task",
        "copilot_messages",
        "copilot_business_tasks",
        ["tenant_id", "user_id", "conversation_id", "business_task_id"],
        ["tenant_id", "user_id", "conversation_id", "id"],
        ondelete="RESTRICT",
    )

    op.add_column("copilot_agent_runs", sa.Column("business_task_id", sa.BigInteger(), nullable=True))
    op.add_column("copilot_agent_runs", sa.Column("task_version", sa.Integer(), nullable=True))
    op.create_index(
        "ix_copilot_agent_runs_business_task",
        "copilot_agent_runs",
        ["tenant_id", "business_task_id", "started_at"],
    )
    op.create_foreign_key(
        "fk_copilot_agent_runs_business_task",
        "copilot_agent_runs",
        "copilot_business_tasks",
        ["tenant_id", "user_id", "conversation_id", "business_task_id"],
        ["tenant_id", "user_id", "conversation_id", "id"],
        ondelete="RESTRICT",
    )

    op.add_column("copilot_intent_contexts", sa.Column("business_task_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        "fk_copilot_intent_context_business_task",
        "copilot_intent_contexts",
        "copilot_business_tasks",
        ["tenant_id", "user_id", "conversation_id", "business_task_id"],
        ["tenant_id", "user_id", "conversation_id", "id"],
        ondelete="SET NULL",
    )

    op.add_column(
        "copilot_pending_skill_invocations",
        sa.Column("business_task_id", sa.BigInteger(), nullable=True),
    )
    op.create_foreign_key(
        "fk_pending_skill_business_task",
        "copilot_pending_skill_invocations",
        "copilot_business_tasks",
        ["tenant_id", "user_id", "conversation_id", "business_task_id"],
        ["tenant_id", "user_id", "conversation_id", "id"],
        ondelete="SET NULL",
    )
    op.execute("DROP INDEX IF EXISTS uq_pending_skill_active_conversation")
    op.create_index(
        "uq_pending_skill_active_task",
        "copilot_pending_skill_invocations",
        ["tenant_id", "user_id", "conversation_id", "business_task_id"],
        unique=True,
        postgresql_where=sa.text("status = 'COLLECTING_INPUT' AND business_task_id IS NOT NULL"),
    )
    op.create_index(
        "uq_pending_skill_active_legacy",
        "copilot_pending_skill_invocations",
        ["tenant_id", "user_id", "conversation_id"],
        unique=True,
        postgresql_where=sa.text("status = 'COLLECTING_INPUT' AND business_task_id IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_pending_skill_active_legacy", table_name="copilot_pending_skill_invocations")
    op.drop_index("uq_pending_skill_active_task", table_name="copilot_pending_skill_invocations")
    op.create_index(
        "uq_pending_skill_active_conversation",
        "copilot_pending_skill_invocations",
        ["tenant_id", "user_id", "conversation_id"],
        unique=True,
        postgresql_where=sa.text("status = 'COLLECTING_INPUT'"),
    )
    op.drop_constraint("fk_pending_skill_business_task", "copilot_pending_skill_invocations", type_="foreignkey")
    op.drop_column("copilot_pending_skill_invocations", "business_task_id")

    op.drop_constraint("fk_copilot_intent_context_business_task", "copilot_intent_contexts", type_="foreignkey")
    op.drop_column("copilot_intent_contexts", "business_task_id")

    op.drop_constraint("fk_copilot_agent_runs_business_task", "copilot_agent_runs", type_="foreignkey")
    op.drop_index("ix_copilot_agent_runs_business_task", table_name="copilot_agent_runs")
    op.drop_column("copilot_agent_runs", "task_version")
    op.drop_column("copilot_agent_runs", "business_task_id")

    op.drop_constraint("fk_copilot_messages_business_task", "copilot_messages", type_="foreignkey")
    op.drop_index("ix_copilot_messages_business_task", table_name="copilot_messages")
    op.drop_column("copilot_messages", "business_task_id")

    op.drop_constraint("fk_copilot_conversations_active_task", "copilot_conversations", type_="foreignkey")
    op.drop_column("copilot_conversations", "active_task_id")

    op.drop_index("ix_copilot_business_tasks_tenant_id", table_name="copilot_business_tasks")
    op.drop_index("ix_copilot_business_tasks_expiry", table_name="copilot_business_tasks")
    op.drop_index("ix_copilot_business_tasks_status", table_name="copilot_business_tasks")
    op.drop_index("ix_copilot_business_tasks_owner_updated", table_name="copilot_business_tasks")
    op.drop_table("copilot_business_tasks")
    op.drop_constraint("uq_copilot_messages_owner_id", "copilot_messages", type_="unique")
