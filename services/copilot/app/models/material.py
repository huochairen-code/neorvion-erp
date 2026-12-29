"""V1 企业素材库。素材按租户共享，收藏按用户隔离。

生成任务、模型参数和对话引用由后续业务表承载，不堆进 Material。
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.mixins import TenantMixin, TimestampMixin


class MaterialSourceType(StrEnum):
    UPLOAD = "UPLOAD"
    AI_GENERATED = "AI_GENERATED"
    AI_EDITED = "AI_EDITED"
    AGENT_GENERATED = "AGENT_GENERATED"


class MaterialStatus(StrEnum):
    ACTIVE = "ACTIVE"
    DELETED = "DELETED"


class MaterialAuditAction(StrEnum):
    UPLOAD = "UPLOAD"
    UPDATE = "UPDATE"
    MOVE = "MOVE"
    FAVORITE = "FAVORITE"
    UNFAVORITE = "UNFAVORITE"
    SOFT_DELETE = "SOFT_DELETE"
    RESTORE = "RESTORE"
    PURGE = "PURGE"
    DOWNLOAD = "DOWNLOAD"
    PREVIEW = "PREVIEW"


class MaterialFolder(TimestampMixin, TenantMixin, Base):
    __tablename__ = "copilot_material_folders"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_copilot_material_folders_tenant_id"),
        UniqueConstraint("tenant_id", "name", name="uq_copilot_material_folders_name"),
        Index("ix_copilot_material_folders_tenant", "tenant_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    created_by: Mapped[int] = mapped_column(BigInteger, nullable=False)


class MaterialTag(TimestampMixin, TenantMixin, Base):
    __tablename__ = "copilot_material_tags"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_copilot_material_tags_tenant_id"),
        UniqueConstraint("tenant_id", "name", name="uq_copilot_material_tags_name"),
        Index("ix_copilot_material_tags_tenant", "tenant_id", "name"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(40), nullable=False)
    created_by: Mapped[int] = mapped_column(BigInteger, nullable=False)


class Material(TimestampMixin, TenantMixin, Base):
    __tablename__ = "copilot_materials"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_copilot_materials_tenant_id"),
        UniqueConstraint("object_key", name="uq_copilot_materials_object_key"),
        CheckConstraint(
            "source_type IN ('UPLOAD','AI_GENERATED','AI_EDITED','AGENT_GENERATED')",
            name="ck_copilot_materials_source_type",
        ),
        CheckConstraint("status IN ('ACTIVE','DELETED')", name="ck_copilot_materials_status"),
        CheckConstraint("file_size > 0", name="ck_copilot_materials_file_size"),
        CheckConstraint("width > 0 AND height > 0", name="ck_copilot_materials_dimensions"),
        CheckConstraint(
            "mime_type IN ('image/png','image/jpeg','image/webp')",
            name="ck_copilot_materials_mime",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "folder_id"],
            ["copilot_material_folders.tenant_id", "copilot_material_folders.id"],
            ondelete="SET NULL",
            name="fk_copilot_materials_folder",
        ),
        Index("ix_copilot_materials_list", "tenant_id", "status", "created_at"),
        Index("ix_copilot_materials_folder", "tenant_id", "folder_id", "status"),
        Index("ix_copilot_materials_source", "tenant_id", "source_type", "status"),
        Index("ix_copilot_materials_checksum", "tenant_id", "checksum"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    created_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(180), nullable=False)
    storage_provider: Mapped[str] = mapped_column(String(32), nullable=False, server_default="local")
    object_key: Mapped[str] = mapped_column(String(320), nullable=False)
    thumbnail_object_key: Mapped[str] = mapped_column(String(320), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(64), nullable=False)
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    folder_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="ACTIVE")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MaterialTagRelation(TenantMixin, Base):
    __tablename__ = "copilot_material_tag_relations"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "material_id",
            "tag_id",
            name="uq_copilot_material_tag_relations",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "material_id"],
            ["copilot_materials.tenant_id", "copilot_materials.id"],
            ondelete="CASCADE",
            name="fk_copilot_material_tag_material",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "tag_id"],
            ["copilot_material_tags.tenant_id", "copilot_material_tags.id"],
            ondelete="CASCADE",
            name="fk_copilot_material_tag_tag",
        ),
        Index("ix_copilot_material_tag_tag", "tenant_id", "tag_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    material_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    tag_id: Mapped[int] = mapped_column(BigInteger, nullable=False)


class MaterialFavorite(TimestampMixin, TenantMixin, Base):
    __tablename__ = "copilot_material_favorites"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "user_id",
            "material_id",
            name="uq_copilot_material_favorites_owner",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "material_id"],
            ["copilot_materials.tenant_id", "copilot_materials.id"],
            ondelete="CASCADE",
            name="fk_copilot_material_favorite_material",
        ),
        Index("ix_copilot_material_favorites_user", "tenant_id", "user_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    material_id: Mapped[int] = mapped_column(BigInteger, nullable=False)


class MaterialAudit(TenantMixin, Base):
    """素材操作审计。不记录文件内容、密钥或完整对象路径以外的敏感信息。"""

    __tablename__ = "copilot_material_audits"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_copilot_material_audits_tenant_id"),
        CheckConstraint(
            "action IN ("
            "'UPLOAD','UPDATE','MOVE','FAVORITE','UNFAVORITE',"
            "'SOFT_DELETE','RESTORE','PURGE','DOWNLOAD','PREVIEW'"
            ")",
            name="ck_copilot_material_audits_action",
        ),
        Index("ix_copilot_material_audits_material", "tenant_id", "material_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    material_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    action: Mapped[str] = mapped_column(String(24), nullable=False)
    detail: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
