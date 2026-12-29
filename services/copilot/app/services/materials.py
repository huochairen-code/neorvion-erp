from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.tenant import TenantContext
from app.models.material import (
    Material,
    MaterialAuditAction,
    MaterialFavorite,
    MaterialFolder,
    MaterialSourceType,
    MaterialStatus,
    MaterialTag,
)
from app.repositories.materials import MaterialRepository
from app.schemas.material import (
    MaterialBatchOut,
    MaterialFolderOut,
    MaterialListOut,
    MaterialNavOut,
    MaterialOut,
    MaterialTagOut,
)
from app.storage.base import StorageProvider
from app.storage.factory import get_storage_provider
from app.storage.images import inspect_image, make_thumbnail
from app.storage.keys import build_material_keys

logger = logging.getLogger(__name__)

_FILENAME_RE = re.compile(r"[^A-Za-z0-9._\-\u4e00-\u9fff]+")
_SOURCE_TYPES = {item.value for item in MaterialSourceType}
_SORTS = {"created_at_desc", "created_at_asc", "name_asc", "name_desc", "size_desc"}
_MIME_FILTERS = {"image/png", "image/jpeg", "image/webp"}


class MaterialService:
    """统一素材入口。上传、后续生图和 Agent 工具都必须走 ingest，不能各写一套存文件逻辑。"""

    def __init__(
        self,
        session: AsyncSession,
        context: TenantContext,
        storage: StorageProvider | None = None,
    ) -> None:
        self.session = session
        self.context = context
        self.repo = MaterialRepository(session, context.tenant_id, context.user_id)
        self.storage = storage or get_storage_provider(tenant_id=context.tenant_id)

    async def ingest(
        self,
        payload: bytes,
        *,
        filename: str,
        source_type: str,
        name: str | None = None,
        folder_id: int | None = None,
        tags: list[str] | None = None,
    ) -> MaterialOut:
        if source_type not in _SOURCE_TYPES:
            raise AppError("不支持的素材来源", code=40094, status_code=400)
        inspected = inspect_image(
            payload,
            max_bytes=settings.material_max_upload_bytes,
            max_pixels=settings.material_max_pixels,
        )
        folder = await self._require_folder(folder_id) if folder_id is not None else None
        object_key, thumb_key = build_material_keys(self.context.tenant_id, inspected.extension)
        thumbnail = make_thumbnail(payload, max_edge=settings.material_thumbnail_max_edge)
        uploaded: list[str] = []
        try:
            self.storage.upload(object_key, payload, content_type=inspected.mime_type)
            uploaded.append(object_key)
            self.storage.upload(thumb_key, thumbnail, content_type="image/webp")
            uploaded.append(thumb_key)
            display_name = (name or "").strip() or _stem(filename) or f"素材-{inspected.checksum[:8]}"
            row = Material(
                tenant_id=self.context.tenant_id,
                created_by=self.context.user_id,
                name=display_name[:180],
                original_filename=_safe_filename(filename),
                storage_provider=settings.material_storage_provider.strip().lower() or "local",
                object_key=object_key,
                thumbnail_object_key=thumb_key,
                mime_type=inspected.mime_type,
                file_size=inspected.file_size,
                width=inspected.width,
                height=inspected.height,
                checksum=inspected.checksum,
                source_type=source_type,
                folder_id=folder.id if folder is not None else None,
                status=MaterialStatus.ACTIVE,
            )
            self.session.add(row)
            await self.session.flush()
            if tags:
                await self._assign_tags(row.id, tags)
            await self.repo.add_audit(
                material_id=row.id,
                action=MaterialAuditAction.UPLOAD,
                detail={
                    "source_type": source_type,
                    "mime_type": inspected.mime_type,
                    "file_size": inspected.file_size,
                    "width": inspected.width,
                    "height": inspected.height,
                    "checksum": inspected.checksum,
                },
            )
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            self._cleanup_objects(uploaded)
            raise
        await self.session.refresh(row)
        logger.info(
            "material ingested id=%s source=%s size=%s",
            row.id,
            source_type,
            inspected.file_size,
        )
        return await self._to_out(row, file_available=True)

    async def upload(
        self,
        payload: bytes,
        *,
        filename: str,
        name: str | None = None,
        folder_id: int | None = None,
        tags: list[str] | None = None,
    ) -> MaterialOut:
        return await self.ingest(
            payload,
            filename=filename,
            source_type=MaterialSourceType.UPLOAD,
            name=name,
            folder_id=folder_id,
            tags=tags,
        )

    async def nav(self) -> MaterialNavOut:
        active, deleted, favorites = await self.repo.counts()
        folders = [
            MaterialFolderOut(
                id=folder.id,
                name=folder.name,
                material_count=count,
                created_at=folder.created_at,
            )
            for folder, count in await self.repo.list_folders()
        ]
        tags = [MaterialTagOut.model_validate(item) for item in await self.repo.list_tags()]
        return MaterialNavOut(
            total_active=active,
            total_deleted=deleted,
            favorite_count=favorites,
            folders=folders,
            tags=tags,
        )

    async def list_materials(
        self,
        *,
        page: int,
        page_size: int,
        status: str = MaterialStatus.ACTIVE,
        folder_id: int | None = None,
        uncategorized: bool = False,
        source_type: str | None = None,
        mime_type: str | None = None,
        tag_id: int | None = None,
        favorite_only: bool = False,
        keyword: str | None = None,
        sort: str = "created_at_desc",
    ) -> MaterialListOut:
        if status not in {MaterialStatus.ACTIVE, MaterialStatus.DELETED}:
            raise AppError("素材状态无效", code=40095, status_code=400)
        if source_type and source_type not in _SOURCE_TYPES:
            raise AppError("不支持的素材来源", code=40094, status_code=400)
        if mime_type and mime_type not in _MIME_FILTERS:
            raise AppError("不支持的文件类型筛选", code=40090, status_code=400)
        if sort not in _SORTS:
            raise AppError("不支持的排序", code=40095, status_code=400)
        rows, total = await self.repo.list_materials(
            page=page,
            page_size=page_size,
            status=status,
            folder_id=folder_id,
            uncategorized=uncategorized,
            source_type=source_type,
            mime_type=mime_type,
            tag_id=tag_id,
            favorite_only=favorite_only,
            keyword=keyword,
            sort=sort,
        )
        return MaterialListOut(
            items=await self._to_outs(rows),
            total=total,
            page=page,
            page_size=page_size,
        )

    async def get(self, material_id: int, *, include_deleted: bool = False) -> MaterialOut:
        row = await self._require_material(material_id, include_deleted=include_deleted)
        available = self.storage.exists(row.object_key)
        return await self._to_out(row, file_available=available)

    async def patch(
        self,
        material_id: int,
        *,
        name: str | None = None,
        folder_id: int | None = None,
        clear_folder: bool = False,
        tags: list[str] | None = None,
    ) -> MaterialOut:
        row = await self._require_material(material_id)
        changed: dict[str, object] = {}
        if name is not None:
            row.name = name.strip()[:180]
            changed["name"] = row.name
        if clear_folder:
            row.folder_id = None
            changed["folder_id"] = None
        elif folder_id is not None:
            folder = await self._require_folder(folder_id)
            row.folder_id = folder.id
            changed["folder_id"] = folder.id
        if tags is not None:
            await self._assign_tags(row.id, tags)
            changed["tags"] = [item.strip() for item in tags if item.strip()][:20]
        row.updated_at = datetime.now(UTC)
        action = (
            MaterialAuditAction.MOVE
            if "folder_id" in changed and len(changed) == 1
            else MaterialAuditAction.UPDATE
        )
        await self.repo.add_audit(material_id=row.id, action=action, detail=changed)
        await self.session.commit()
        await self.session.refresh(row)
        return await self._to_out(row)

    async def favorite(self, material_id: int, *, enabled: bool) -> MaterialOut:
        row = await self._require_material(material_id)
        existing = await self.repo.get_favorite(material_id)
        if enabled and existing is None:
            self.session.add(
                MaterialFavorite(
                    tenant_id=self.context.tenant_id,
                    user_id=self.context.user_id,
                    material_id=material_id,
                )
            )
            await self.repo.add_audit(material_id=material_id, action=MaterialAuditAction.FAVORITE)
        elif not enabled and existing is not None:
            await self.session.delete(existing)
            await self.repo.add_audit(material_id=material_id, action=MaterialAuditAction.UNFAVORITE)
        await self.session.commit()
        await self.session.refresh(row)
        return await self._to_out(row)

    async def soft_delete(self, material_id: int) -> MaterialOut:
        row = await self._require_material(material_id)
        from app.repositories.creative import CreativeRepository

        if await CreativeRepository(self.session, self.context.tenant_id).material_in_active_tasks(material_id):
            raise AppError("该素材正被图片编辑任务使用，完成后才能删除", code=40973, status_code=409)
        now = datetime.now(UTC)
        row.status = MaterialStatus.DELETED
        row.deleted_at = now
        row.updated_at = now
        await self.repo.add_audit(material_id=row.id, action=MaterialAuditAction.SOFT_DELETE)
        await self.session.commit()
        await self.session.refresh(row)
        return await self._to_out(row)

    async def restore(self, material_id: int) -> MaterialOut:
        row = await self._require_material(material_id, include_deleted=True)
        if row.status != MaterialStatus.DELETED:
            raise AppError("素材不在回收站中", code=40096, status_code=400)
        row.status = MaterialStatus.ACTIVE
        row.deleted_at = None
        row.updated_at = datetime.now(UTC)
        await self.repo.add_audit(material_id=row.id, action=MaterialAuditAction.RESTORE)
        await self.session.commit()
        await self.session.refresh(row)
        return await self._to_out(row, file_available=self.storage.exists(row.object_key))

    async def purge(self, material_id: int) -> None:
        row = await self._require_material(material_id, include_deleted=True)
        if row.status != MaterialStatus.DELETED:
            raise AppError("请先将素材移入回收站再永久删除", code=40096, status_code=400)
        from app.repositories.creative import CreativeRepository

        if await CreativeRepository(self.session, self.context.tenant_id).material_referenced(material_id):
            raise AppError(
                "该素材被创作任务引用，永久删除会让历史无法解释。请保留文件或仅移入回收站。",
                code=40974,
                status_code=409,
            )
        keys = [row.object_key, row.thumbnail_object_key]
        material_id_value = row.id
        await self.repo.add_audit(
            material_id=material_id_value,
            action=MaterialAuditAction.PURGE,
            detail={"checksum": row.checksum, "file_size": row.file_size},
        )
        await self.session.delete(row)
        await self.session.commit()
        self._cleanup_objects(keys)
        logger.info("material purged id=%s", material_id_value)

    async def batch(self, action: str, ids: list[int], *, folder_id: int | None = None) -> MaterialBatchOut:
        unique_ids = list(dict.fromkeys(ids))
        affected = 0
        failed: list[int] = []
        if action == "move" and folder_id is not None:
            await self._require_folder(folder_id)
        for material_id in unique_ids:
            try:
                if action == "delete":
                    await self.soft_delete(material_id)
                elif action == "restore":
                    await self.restore(material_id)
                elif action == "purge":
                    await self.purge(material_id)
                elif action == "move":
                    await self.patch(material_id, folder_id=folder_id, clear_folder=folder_id is None)
                else:
                    raise AppError("不支持的批量操作", code=40095, status_code=400)
                affected += 1
            except AppError:
                failed.append(material_id)
        return MaterialBatchOut(affected=affected, failed_ids=failed)

    async def preview_path(self, material_id: int, *, original: bool = False) -> tuple[str, str, Path | bytes]:
        row = await self._require_material(material_id, include_deleted=True)
        key = row.object_key if original else row.thumbnail_object_key
        mime = row.mime_type if original else "image/webp"
        filename = row.original_filename if original else f"{row.id}.webp"
        if not original and not self.storage.exists(key):
            key = row.object_key
            mime = row.mime_type
            filename = row.original_filename
        local = self.storage.resolve_local_path(key)
        if local is not None:
            return filename, mime, local
        return filename, mime, self.storage.download(key)

    async def download_path(self, material_id: int) -> tuple[str, str, Path | bytes]:
        row = await self._require_material(material_id, include_deleted=True)
        await self.repo.add_audit(material_id=row.id, action=MaterialAuditAction.DOWNLOAD)
        await self.session.commit()
        local = self.storage.resolve_local_path(row.object_key)
        if local is not None:
            return row.original_filename, row.mime_type, local
        return row.original_filename, row.mime_type, self.storage.download(row.object_key)

    async def zip_download(self, ids: list[int]) -> tuple[str, bytes]:
        unique_ids = list(dict.fromkeys(ids))[:50]
        buffer = BytesIO()
        packed = 0
        with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
            for material_id in unique_ids:
                row = await self.repo.get_material(material_id, include_deleted=True)
                if row is None:
                    continue
                try:
                    payload = self.storage.download(row.object_key)
                except AppError:
                    continue
                archive.writestr(f"{row.id}_{_safe_filename(row.original_filename)}", payload)
                packed += 1
        if packed == 0:
            raise AppError("没有可下载的素材文件", code=40491, status_code=404)
        await self.repo.add_audit(
            material_id=None,
            action=MaterialAuditAction.DOWNLOAD,
            detail={"count": packed, "ids": unique_ids[:packed]},
        )
        await self.session.commit()
        return "materials.zip", buffer.getvalue()

    async def create_folder(self, name: str) -> MaterialFolderOut:
        cleaned = name.strip()
        if not cleaned:
            raise AppError("分类名称不能为空", code=40097, status_code=400)
        existing = await self.repo.get_folder_by_name(cleaned)
        if existing is not None:
            raise AppError("分类名称已存在", code=40990, status_code=409)
        folder = MaterialFolder(
            tenant_id=self.context.tenant_id,
            name=cleaned,
            created_by=self.context.user_id,
        )
        self.session.add(folder)
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise AppError("分类名称已存在", code=40990, status_code=409) from exc
        await self.session.refresh(folder)
        return MaterialFolderOut(
            id=folder.id, name=folder.name, material_count=0, created_at=folder.created_at
        )

    async def rename_folder(self, folder_id: int, name: str) -> MaterialFolderOut:
        folder = await self._require_folder(folder_id)
        cleaned = name.strip()
        if not cleaned:
            raise AppError("分类名称不能为空", code=40097, status_code=400)
        conflict = await self.repo.get_folder_by_name(cleaned)
        if conflict is not None and conflict.id != folder.id:
            raise AppError("分类名称已存在", code=40990, status_code=409)
        folder.name = cleaned
        folder.updated_at = datetime.now(UTC)
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise AppError("分类名称已存在", code=40990, status_code=409) from exc
        await self.session.refresh(folder)
        return MaterialFolderOut(
            id=folder.id, name=folder.name, material_count=0, created_at=folder.created_at
        )

    async def delete_folder(self, folder_id: int) -> None:
        folder = await self._require_folder(folder_id)
        await self.repo.clear_folder_id(folder_id)
        await self.session.delete(folder)
        await self.session.commit()

    async def create_tag(self, name: str) -> MaterialTagOut:
        tag = await self._get_or_create_tag(name)
        await self.session.commit()
        await self.session.refresh(tag)
        return MaterialTagOut.model_validate(tag)

    async def delete_tag(self, tag_id: int) -> None:
        tag = next((item for item in await self.repo.list_tags() if item.id == tag_id), None)
        if tag is None:
            raise AppError("标签不存在", code=40492, status_code=404)
        await self.session.delete(tag)
        await self.session.commit()

    async def _assign_tags(self, material_id: int, names: list[str]) -> None:
        tag_ids: list[int] = []
        seen: set[str] = set()
        for raw in names:
            cleaned = raw.strip()
            if not cleaned or cleaned in seen:
                continue
            seen.add(cleaned)
            tag = await self._get_or_create_tag(cleaned)
            tag_ids.append(tag.id)
            if len(tag_ids) >= 20:
                break
        await self.repo.replace_tags(material_id, tag_ids)

    async def _get_or_create_tag(self, name: str) -> MaterialTag:
        cleaned = name.strip()[:40]
        if not cleaned:
            raise AppError("标签不能为空", code=40098, status_code=400)
        existing = await self.repo.get_tag_by_name(cleaned)
        if existing is not None:
            return existing
        tag = MaterialTag(
            tenant_id=self.context.tenant_id,
            name=cleaned,
            created_by=self.context.user_id,
        )
        try:
            async with self.session.begin_nested():
                self.session.add(tag)
                await self.session.flush()
        except IntegrityError:
            existing = await self.repo.get_tag_by_name(cleaned)
            if existing is None:
                raise
            return existing
        return tag

    async def _require_material(self, material_id: int, *, include_deleted: bool = False) -> Material:
        row = await self.repo.get_material(material_id, include_deleted=include_deleted)
        if row is None:
            raise AppError("素材不存在", code=40490, status_code=404)
        return row

    async def _require_folder(self, folder_id: int) -> MaterialFolder:
        folder = await self.repo.get_folder(folder_id)
        if folder is None:
            raise AppError("分类不存在", code=40492, status_code=404)
        return folder

    async def _to_out(self, row: Material, *, file_available: bool | None = None) -> MaterialOut:
        items = await self._to_outs([row], file_available=file_available)
        return items[0]

    async def _to_outs(
        self, rows: list[Material], *, file_available: bool | None = None
    ) -> list[MaterialOut]:
        ids = [row.id for row in rows]
        tags = await self.repo.tags_for(ids)
        favorites = await self.repo.favorite_ids(ids)
        folder_ids = {row.folder_id for row in rows if row.folder_id is not None}
        folders = {
            folder.id: folder
            for folder, _count in await self.repo.list_folders()
            if folder.id in folder_ids
        }
        return [
            MaterialOut(
                id=row.id,
                name=row.name,
                original_filename=row.original_filename,
                mime_type=row.mime_type,
                file_size=row.file_size,
                width=row.width,
                height=row.height,
                checksum=row.checksum,
                source_type=row.source_type,
                folder_id=row.folder_id,
                folder_name=folders[row.folder_id].name if row.folder_id in folders else None,
                status=row.status,
                created_by=row.created_by,
                created_at=row.created_at,
                updated_at=row.updated_at,
                deleted_at=row.deleted_at,
                tags=[MaterialTagOut.model_validate(item) for item in tags.get(row.id, [])],
                is_favorite=row.id in favorites,
                file_available=file_available,
            )
            for row in rows
        ]

    def _cleanup_objects(self, keys: list[str]) -> None:
        for key in keys:
            try:
                self.storage.delete(key)
            except Exception:
                logger.warning("failed to cleanup material object key=%s", key)


def _safe_filename(name: str) -> str:
    raw = Path(name.replace("\\", "/")).name.strip()
    if not raw or raw in {".", ".."}:
        return "image"
    cleaned = _FILENAME_RE.sub("_", raw).strip("._") or "image"
    return cleaned[:180]


def _stem(name: str) -> str:
    cleaned = _safe_filename(name)
    if "." in cleaned:
        return cleaned.rsplit(".", 1)[0]
    return cleaned
