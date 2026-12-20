"""V20：用户长期记忆、提取任务、来源与变更历史。

Revision ID: 20261220_0023
Revises: 20261217_0022

V19 长期记忆未落地，本迁移补齐 V20 所需最小存储。
不修改 copilot_messages / copilot_business_tasks / LangGraph Checkpoint。

失败策略：约束创建失败时整次 migration 回滚。
回滚：删除本版新增表；不删除历史消息或已有任务记忆。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261220_0023"
down_revision: str | None = "20261217_0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "copilot_user_memory_settings",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("auto_extract_enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_copilot_user_memory_settings_tenant_id"),
        sa.UniqueConstraint("tenant_id", "user_id", name="uq_copilot_user_memory_settings_owner"),
    )
    op.create_index(
        "ix_copilot_user_memory_settings_tenant_id",
        "copilot_user_memory_settings",
        ["tenant_id"],
    )

    op.create_table(
        "copilot_user_memories",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("memory_type", sa.String(length=32), nullable=False),
        sa.Column("memory_key", sa.String(length=96), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "structured_value",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=16), server_default="CANDIDATE", nullable=False),
        sa.Column("source", sa.String(length=16), server_default="EXTRACTION", nullable=False),
        sa.Column("explicit", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("supersedes_id", sa.BigInteger(), nullable=True),
        sa.Column("last_confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "memory_type IN ("
            "'USER_PREFERENCE','USER_PROFILE','BUSINESS_PREFERENCE',"
            "'WORKFLOW_PREFERENCE','USER_CONSTRAINT')",
            name="ck_copilot_user_memories_type",
        ),
        sa.CheckConstraint(
            "status IN ('CANDIDATE','ACTIVE','SUPERSEDED','DELETED')",
            name="ck_copilot_user_memories_status",
        ),
        sa.CheckConstraint(
            "source IN ('EXTRACTION','USER','SYSTEM')",
            name="ck_copilot_user_memories_source",
        ),
        sa.CheckConstraint("version >= 1", name="ck_copilot_user_memories_version"),
        sa.CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="ck_copilot_user_memories_confidence",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_copilot_user_memories_tenant_id"),
    )
    op.create_index(
        "ix_copilot_user_memories_owner_key",
        "copilot_user_memories",
        ["tenant_id", "user_id", "memory_key", "status"],
    )
    op.create_index(
        "ix_copilot_user_memories_owner_status",
        "copilot_user_memories",
        ["tenant_id", "user_id", "status", "updated_at"],
    )
    op.create_index(
        "uq_copilot_user_memories_active_key",
        "copilot_user_memories",
        ["tenant_id", "user_id", "memory_key"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )
    op.create_index(
        "uq_copilot_user_memories_candidate_key",
        "copilot_user_memories",
        ["tenant_id", "user_id", "memory_key"],
        unique=True,
        postgresql_where=sa.text("status = 'CANDIDATE'"),
    )
    op.create_index("ix_copilot_user_memories_tenant_id", "copilot_user_memories", ["tenant_id"])

    op.create_table(
        "copilot_memory_extraction_jobs",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("conversation_id", sa.BigInteger(), nullable=True),
        sa.Column("user_message_id", sa.BigInteger(), nullable=True),
        sa.Column("assistant_message_id", sa.BigInteger(), nullable=False),
        sa.Column("agent_run_id", sa.BigInteger(), nullable=True),
        sa.Column("business_task_id", sa.BigInteger(), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="PENDING", nullable=False),
        sa.Column("skip_reason", sa.String(length=64), nullable=True),
        sa.Column("error_code", sa.Integer(), nullable=True),
        sa.Column("error_message", sa.String(length=500), nullable=True),
        sa.Column("retry_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default="3", nullable=False),
        sa.Column("extracted_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("written_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("candidate_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("skipped_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("model_latency_ms", sa.Integer(), nullable=True),
        sa.Column("prompt_tokens", sa.Integer(), nullable=True),
        sa.Column("completion_tokens", sa.Integer(), nullable=True),
        sa.Column("model_name", sa.String(length=64), nullable=True),
        sa.Column("lease_owner", sa.String(length=96), nullable=True),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "status IN ('PENDING','RUNNING','SUCCEEDED','FAILED','SKIPPED','CANCELLED')",
            name="ck_copilot_memory_extraction_jobs_status",
        ),
        sa.CheckConstraint("retry_count >= 0", name="ck_copilot_memory_extraction_jobs_retry"),
        sa.CheckConstraint("max_attempts >= 1", name="ck_copilot_memory_extraction_jobs_attempts"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_copilot_memory_extraction_jobs_tenant_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "assistant_message_id",
            name="uq_copilot_memory_extraction_jobs_assistant",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id", "conversation_id"],
            [
                "copilot_conversations.tenant_id",
                "copilot_conversations.user_id",
                "copilot_conversations.id",
            ],
            ondelete="SET NULL",
            name="fk_copilot_memory_extraction_jobs_conversation",
        ),
    )
    op.create_index(
        "ix_copilot_memory_extraction_jobs_recover",
        "copilot_memory_extraction_jobs",
        ["status", "lease_until", "created_at"],
    )
    op.create_index(
        "ix_copilot_memory_extraction_jobs_owner",
        "copilot_memory_extraction_jobs",
        ["tenant_id", "user_id", "created_at"],
    )
    op.create_index(
        "ix_copilot_memory_extraction_jobs_tenant_id",
        "copilot_memory_extraction_jobs",
        ["tenant_id"],
    )

    op.create_table(
        "copilot_memory_sources",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("memory_id", sa.BigInteger(), nullable=False),
        sa.Column("conversation_id", sa.BigInteger(), nullable=True),
        sa.Column("business_task_id", sa.BigInteger(), nullable=True),
        sa.Column("agent_run_id", sa.BigInteger(), nullable=True),
        sa.Column("message_id", sa.BigInteger(), nullable=True),
        sa.Column("extraction_job_id", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_copilot_memory_sources_tenant_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "memory_id",
            "extraction_job_id",
            "message_id",
            name="uq_copilot_memory_sources_job_message",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "memory_id"],
            ["copilot_user_memories.tenant_id", "copilot_user_memories.id"],
            ondelete="CASCADE",
            name="fk_copilot_memory_sources_memory",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id", "conversation_id"],
            [
                "copilot_conversations.tenant_id",
                "copilot_conversations.user_id",
                "copilot_conversations.id",
            ],
            ondelete="SET NULL",
            name="fk_copilot_memory_sources_conversation",
        ),
    )
    op.create_index(
        "ix_copilot_memory_sources_memory",
        "copilot_memory_sources",
        ["tenant_id", "memory_id"],
    )
    op.create_index(
        "ix_copilot_memory_sources_conversation",
        "copilot_memory_sources",
        ["tenant_id", "conversation_id"],
    )
    op.create_index("ix_copilot_memory_sources_tenant_id", "copilot_memory_sources", ["tenant_id"])

    op.create_table(
        "copilot_memory_revisions",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("memory_id", sa.BigInteger(), nullable=False),
        sa.Column("memory_key", sa.String(length=96), nullable=False),
        sa.Column("operation", sa.String(length=16), nullable=False),
        sa.Column("actor", sa.String(length=16), nullable=False),
        sa.Column("from_status", sa.String(length=16), nullable=True),
        sa.Column("to_status", sa.String(length=16), nullable=True),
        sa.Column("from_content", sa.Text(), nullable=True),
        sa.Column("to_content", sa.Text(), nullable=True),
        sa.Column("extraction_job_id", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "operation IN ("
            "'CREATE','UPSERT','SUPERSEDE','DELETE','CONFIRM','REJECT','RESTORE','PATCH','DEDUP')",
            name="ck_copilot_memory_revisions_operation",
        ),
        sa.CheckConstraint(
            "actor IN ('USER','SYSTEM','EXTRACTION')",
            name="ck_copilot_memory_revisions_actor",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_copilot_memory_revisions_tenant_id"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "memory_id"],
            ["copilot_user_memories.tenant_id", "copilot_user_memories.id"],
            ondelete="CASCADE",
            name="fk_copilot_memory_revisions_memory",
        ),
    )
    op.create_index(
        "ix_copilot_memory_revisions_memory",
        "copilot_memory_revisions",
        ["tenant_id", "memory_id", "created_at"],
    )
    op.create_index(
        "ix_copilot_memory_revisions_tenant_id",
        "copilot_memory_revisions",
        ["tenant_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_copilot_memory_revisions_tenant_id", table_name="copilot_memory_revisions")
    op.drop_index("ix_copilot_memory_revisions_memory", table_name="copilot_memory_revisions")
    op.drop_table("copilot_memory_revisions")
    op.drop_index("ix_copilot_memory_sources_tenant_id", table_name="copilot_memory_sources")
    op.drop_index("ix_copilot_memory_sources_conversation", table_name="copilot_memory_sources")
    op.drop_index("ix_copilot_memory_sources_memory", table_name="copilot_memory_sources")
    op.drop_table("copilot_memory_sources")
    op.drop_index("ix_copilot_memory_extraction_jobs_tenant_id", table_name="copilot_memory_extraction_jobs")
    op.drop_index("ix_copilot_memory_extraction_jobs_owner", table_name="copilot_memory_extraction_jobs")
    op.drop_index("ix_copilot_memory_extraction_jobs_recover", table_name="copilot_memory_extraction_jobs")
    op.drop_table("copilot_memory_extraction_jobs")
    op.drop_index("ix_copilot_user_memories_tenant_id", table_name="copilot_user_memories")
    op.drop_index("uq_copilot_user_memories_candidate_key", table_name="copilot_user_memories")
    op.drop_index("uq_copilot_user_memories_active_key", table_name="copilot_user_memories")
    op.drop_index("ix_copilot_user_memories_owner_status", table_name="copilot_user_memories")
    op.drop_index("ix_copilot_user_memories_owner_key", table_name="copilot_user_memories")
    op.drop_table("copilot_user_memories")
    op.drop_index("ix_copilot_user_memory_settings_tenant_id", table_name="copilot_user_memory_settings")
    op.drop_table("copilot_user_memory_settings")
