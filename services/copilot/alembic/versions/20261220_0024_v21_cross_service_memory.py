"""V21：记忆作用域、共享授权、租户公共记忆与访问审计。

Revision ID: 20261220_0024
Revises: 20261220_0023

现有 V20 记忆迁移为 Copilot SERVICE_PRIVATE，不自动开放给 Knowledge。
TENANT_SHARED 独立建表，禁止 user_id=0。GLOBAL 不落库。

失败策略：约束创建失败时整次 migration 回滚。
回滚：删除本版新增列/表/索引，恢复 V20 部分唯一索引。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261220_0024"
down_revision: str | None = "20261220_0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "copilot_user_memory_settings",
        sa.Column(
            "cross_service_share_enabled",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )

    op.add_column(
        "copilot_user_memories",
        sa.Column(
            "scope",
            sa.String(length=24),
            server_default="SERVICE_PRIVATE",
            nullable=False,
        ),
    )
    op.add_column(
        "copilot_user_memories",
        sa.Column(
            "source_service",
            sa.String(length=32),
            server_default="copilot",
            nullable=False,
        ),
    )
    op.add_column(
        "copilot_user_memories",
        sa.Column(
            "owner_service",
            sa.String(length=32),
            server_default="copilot",
            nullable=False,
        ),
    )
    op.add_column(
        "copilot_user_memories",
        sa.Column(
            "allowed_services",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_copilot_user_memories_scope",
        "copilot_user_memories",
        "scope IN ('SERVICE_PRIVATE','USER_SHARED')",
    )
    op.create_check_constraint(
        "ck_copilot_user_memories_owner_ns",
        "copilot_user_memories",
        "(scope = 'SERVICE_PRIVATE' AND owner_service <> '') OR "
        "(scope = 'USER_SHARED' AND owner_service = '')",
    )

    op.execute(
        sa.text(
            "UPDATE copilot_user_memories SET "
            "scope = 'SERVICE_PRIVATE', "
            "source_service = 'copilot', "
            "owner_service = 'copilot', "
            "allowed_services = '[]'::jsonb "
            "WHERE scope IS NULL OR source_service IS NULL OR owner_service IS NULL"
        )
    )

    op.drop_index("uq_copilot_user_memories_active_key", table_name="copilot_user_memories")
    op.drop_index("uq_copilot_user_memories_candidate_key", table_name="copilot_user_memories")
    op.create_index(
        "uq_copilot_user_memories_active_ns",
        "copilot_user_memories",
        ["tenant_id", "user_id", "memory_key", "scope", "owner_service"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )
    op.create_index(
        "uq_copilot_user_memories_candidate_ns",
        "copilot_user_memories",
        ["tenant_id", "user_id", "memory_key", "scope", "owner_service"],
        unique=True,
        postgresql_where=sa.text("status = 'CANDIDATE'"),
    )

    op.drop_constraint("ck_copilot_memory_revisions_operation", "copilot_memory_revisions")
    op.create_check_constraint(
        "ck_copilot_memory_revisions_operation",
        "copilot_memory_revisions",
        "operation IN ("
        "'CREATE','UPSERT','SUPERSEDE','DELETE','CONFIRM','REJECT','RESTORE',"
        "'PATCH','DEDUP','SHARE','UNSHARE','SCOPE')",
    )

    op.create_table(
        "copilot_memory_share_grants",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("target_service", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="ACTIVE", nullable=False),
        sa.Column(
            "granted_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_copilot_memory_share_grants_tenant_id"),
        sa.UniqueConstraint(
            "tenant_id",
            "user_id",
            "target_service",
            name="uq_copilot_memory_share_grants_target",
        ),
        sa.CheckConstraint("status IN ('ACTIVE','REVOKED')", name="ck_copilot_memory_share_grants_status"),
    )
    op.create_index(
        "ix_copilot_memory_share_grants_owner",
        "copilot_memory_share_grants",
        ["tenant_id", "user_id", "status"],
    )
    op.create_index(
        "ix_copilot_memory_share_grants_tenant_id",
        "copilot_memory_share_grants",
        ["tenant_id"],
    )

    op.create_table(
        "copilot_tenant_memories",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("memory_type", sa.String(length=32), nullable=False),
        sa.Column("memory_key", sa.String(length=96), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "structured_value",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=16), server_default="ACTIVE", nullable=False),
        sa.Column("source_service", sa.String(length=32), server_default="copilot", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("created_by", sa.BigInteger(), nullable=False),
        sa.Column("updated_by", sa.BigInteger(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_copilot_tenant_memories_tenant_id"),
        sa.CheckConstraint(
            "memory_type IN ("
            "'USER_PREFERENCE','USER_PROFILE','BUSINESS_PREFERENCE',"
            "'WORKFLOW_PREFERENCE','USER_CONSTRAINT')",
            name="ck_copilot_tenant_memories_type",
        ),
        sa.CheckConstraint(
            "status IN ('CANDIDATE','ACTIVE','SUPERSEDED','DELETED')",
            name="ck_copilot_tenant_memories_status",
        ),
        sa.CheckConstraint("version >= 1", name="ck_copilot_tenant_memories_version"),
    )
    op.create_index(
        "uq_copilot_tenant_memories_active_key",
        "copilot_tenant_memories",
        ["tenant_id", "memory_key"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )
    op.create_index(
        "ix_copilot_tenant_memories_status",
        "copilot_tenant_memories",
        ["tenant_id", "status", "updated_at"],
    )
    op.create_index("ix_copilot_tenant_memories_tenant_id", "copilot_tenant_memories", ["tenant_id"])

    op.create_table(
        "copilot_memory_candidate_idempotency",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("source_service", sa.String(length=32), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=False),
        sa.Column("memory_id", sa.BigInteger(), nullable=True),
        sa.Column("skip_reason", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "id",
            name="uq_copilot_memory_candidate_idempotency_tenant_id",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "user_id",
            "source_service",
            "request_id",
            name="uq_copilot_memory_candidate_idempotency_req",
        ),
    )
    op.create_index(
        "ix_copilot_memory_candidate_idempotency_tenant_id",
        "copilot_memory_candidate_idempotency",
        ["tenant_id"],
    )

    op.create_table(
        "copilot_memory_access_audits",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("caller_service", sa.String(length=32), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("allowed", sa.Boolean(), nullable=False),
        sa.Column("deny_reason", sa.String(length=64), nullable=True),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column(
            "memory_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "memory_versions",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_copilot_memory_access_audits_tenant_id"),
    )
    op.create_index(
        "ix_copilot_memory_access_audits_created",
        "copilot_memory_access_audits",
        ["tenant_id", "created_at"],
    )
    op.create_index(
        "ix_copilot_memory_access_audits_tenant_id",
        "copilot_memory_access_audits",
        ["tenant_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_copilot_memory_access_audits_tenant_id", table_name="copilot_memory_access_audits")
    op.drop_index("ix_copilot_memory_access_audits_created", table_name="copilot_memory_access_audits")
    op.drop_table("copilot_memory_access_audits")
    op.drop_index(
        "ix_copilot_memory_candidate_idempotency_tenant_id",
        table_name="copilot_memory_candidate_idempotency",
    )
    op.drop_table("copilot_memory_candidate_idempotency")
    op.drop_index("ix_copilot_tenant_memories_tenant_id", table_name="copilot_tenant_memories")
    op.drop_index("ix_copilot_tenant_memories_status", table_name="copilot_tenant_memories")
    op.drop_index("uq_copilot_tenant_memories_active_key", table_name="copilot_tenant_memories")
    op.drop_table("copilot_tenant_memories")
    op.drop_index("ix_copilot_memory_share_grants_tenant_id", table_name="copilot_memory_share_grants")
    op.drop_index("ix_copilot_memory_share_grants_owner", table_name="copilot_memory_share_grants")
    op.drop_table("copilot_memory_share_grants")

    op.drop_constraint("ck_copilot_memory_revisions_operation", "copilot_memory_revisions")
    op.create_check_constraint(
        "ck_copilot_memory_revisions_operation",
        "copilot_memory_revisions",
        "operation IN ("
        "'CREATE','UPSERT','SUPERSEDE','DELETE','CONFIRM','REJECT','RESTORE','PATCH','DEDUP')",
    )

    op.drop_index("uq_copilot_user_memories_candidate_ns", table_name="copilot_user_memories")
    op.drop_index("uq_copilot_user_memories_active_ns", table_name="copilot_user_memories")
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
    op.drop_constraint("ck_copilot_user_memories_owner_ns", "copilot_user_memories")
    op.drop_constraint("ck_copilot_user_memories_scope", "copilot_user_memories")
    op.drop_column("copilot_user_memories", "allowed_services")
    op.drop_column("copilot_user_memories", "owner_service")
    op.drop_column("copilot_user_memories", "source_service")
    op.drop_column("copilot_user_memories", "scope")
    op.drop_column("copilot_user_memory_settings", "cross_service_share_enabled")
