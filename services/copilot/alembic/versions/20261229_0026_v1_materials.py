"""V1：Copilot 企业素材库。租户隔离，收藏按用户独立。

Revision ID: 20261229_0026
Revises: 20261225_0025
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261229_0026"
down_revision: str | None = "20261225_0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "copilot_material_folders",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("created_by", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_copilot_material_folders_tenant_id"),
        sa.UniqueConstraint("tenant_id", "name", name="uq_copilot_material_folders_name"),
    )
    op.create_index(
        "ix_copilot_material_folders_tenant",
        "copilot_material_folders",
        ["tenant_id", "created_at"],
    )

    op.create_table(
        "copilot_material_tags",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(length=40), nullable=False),
        sa.Column("created_by", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_copilot_material_tags_tenant_id"),
        sa.UniqueConstraint("tenant_id", "name", name="uq_copilot_material_tags_name"),
    )
    op.create_index(
        "ix_copilot_material_tags_tenant",
        "copilot_material_tags",
        ["tenant_id", "name"],
    )

    op.create_table(
        "copilot_materials",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("created_by", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(length=180), nullable=False),
        sa.Column("original_filename", sa.String(length=180), nullable=False),
        sa.Column("storage_provider", sa.String(length=32), server_default="local", nullable=False),
        sa.Column("object_key", sa.String(length=320), nullable=False),
        sa.Column("thumbnail_object_key", sa.String(length=320), nullable=False),
        sa.Column("mime_type", sa.String(length=64), nullable=False),
        sa.Column("file_size", sa.BigInteger(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("checksum", sa.String(length=64), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("folder_id", sa.BigInteger(), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="ACTIVE", nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_copilot_materials_tenant_id"),
        sa.UniqueConstraint("object_key", name="uq_copilot_materials_object_key"),
        sa.CheckConstraint(
            "source_type IN ('UPLOAD','AI_GENERATED','AI_EDITED','AGENT_GENERATED')",
            name="ck_copilot_materials_source_type",
        ),
        sa.CheckConstraint("status IN ('ACTIVE','DELETED')", name="ck_copilot_materials_status"),
        sa.CheckConstraint("file_size > 0", name="ck_copilot_materials_file_size"),
        sa.CheckConstraint("width > 0 AND height > 0", name="ck_copilot_materials_dimensions"),
        sa.CheckConstraint(
            "mime_type IN ('image/png','image/jpeg','image/webp')",
            name="ck_copilot_materials_mime",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "folder_id"],
            ["copilot_material_folders.tenant_id", "copilot_material_folders.id"],
            ondelete="SET NULL",
            name="fk_copilot_materials_folder",
        ),
    )
    op.create_index(
        "ix_copilot_materials_list",
        "copilot_materials",
        ["tenant_id", "status", "created_at"],
    )
    op.create_index(
        "ix_copilot_materials_folder",
        "copilot_materials",
        ["tenant_id", "folder_id", "status"],
    )
    op.create_index(
        "ix_copilot_materials_source",
        "copilot_materials",
        ["tenant_id", "source_type", "status"],
    )
    op.create_index(
        "ix_copilot_materials_checksum",
        "copilot_materials",
        ["tenant_id", "checksum"],
    )

    op.create_table(
        "copilot_material_tag_relations",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("material_id", sa.BigInteger(), nullable=False),
        sa.Column("tag_id", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "material_id",
            "tag_id",
            name="uq_copilot_material_tag_relations",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "material_id"],
            ["copilot_materials.tenant_id", "copilot_materials.id"],
            ondelete="CASCADE",
            name="fk_copilot_material_tag_material",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "tag_id"],
            ["copilot_material_tags.tenant_id", "copilot_material_tags.id"],
            ondelete="CASCADE",
            name="fk_copilot_material_tag_tag",
        ),
    )
    op.create_index(
        "ix_copilot_material_tag_tag",
        "copilot_material_tag_relations",
        ["tenant_id", "tag_id"],
    )

    op.create_table(
        "copilot_material_favorites",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("material_id", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "user_id",
            "material_id",
            name="uq_copilot_material_favorites_owner",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "material_id"],
            ["copilot_materials.tenant_id", "copilot_materials.id"],
            ondelete="CASCADE",
            name="fk_copilot_material_favorite_material",
        ),
    )
    op.create_index(
        "ix_copilot_material_favorites_user",
        "copilot_material_favorites",
        ["tenant_id", "user_id"],
    )

    op.create_table(
        "copilot_material_audits",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("material_id", sa.BigInteger(), nullable=True),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("action", sa.String(length=24), nullable=False),
        sa.Column(
            "detail",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_copilot_material_audits_tenant_id"),
        sa.CheckConstraint(
            "action IN ("
            "'UPLOAD','UPDATE','MOVE','FAVORITE','UNFAVORITE',"
            "'SOFT_DELETE','RESTORE','PURGE','DOWNLOAD','PREVIEW'"
            ")",
            name="ck_copilot_material_audits_action",
        ),
    )
    op.create_index(
        "ix_copilot_material_audits_material",
        "copilot_material_audits",
        ["tenant_id", "material_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_copilot_material_audits_material", table_name="copilot_material_audits")
    op.drop_table("copilot_material_audits")
    op.drop_index("ix_copilot_material_favorites_user", table_name="copilot_material_favorites")
    op.drop_table("copilot_material_favorites")
    op.drop_index("ix_copilot_material_tag_tag", table_name="copilot_material_tag_relations")
    op.drop_table("copilot_material_tag_relations")
    op.drop_index("ix_copilot_materials_checksum", table_name="copilot_materials")
    op.drop_index("ix_copilot_materials_source", table_name="copilot_materials")
    op.drop_index("ix_copilot_materials_folder", table_name="copilot_materials")
    op.drop_index("ix_copilot_materials_list", table_name="copilot_materials")
    op.drop_table("copilot_materials")
    op.drop_index("ix_copilot_material_tags_tenant", table_name="copilot_material_tags")
    op.drop_table("copilot_material_tags")
    op.drop_index("ix_copilot_material_folders_tenant", table_name="copilot_material_folders")
    op.drop_table("copilot_material_folders")
