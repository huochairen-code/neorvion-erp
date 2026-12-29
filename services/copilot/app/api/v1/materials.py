from __future__ import annotations

from pathlib import Path
from typing import Annotated, cast
from urllib.parse import quote

from fastapi import APIRouter, File, Form, Query, UploadFile
from fastapi.responses import FileResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    DbSession,
    MaterialDeleteContext,
    MaterialReadContext,
    MaterialUpdateContext,
    MaterialUploadContext,
)
from app.core.config import settings
from app.core.exceptions import AppError
from app.core.permissions import PermissionCode
from app.schemas.common import ApiResponse, ok
from app.schemas.material import (
    MaterialBatchIn,
    MaterialBatchOut,
    MaterialFolderIn,
    MaterialFolderOut,
    MaterialListOut,
    MaterialNavOut,
    MaterialOut,
    MaterialPatch,
    MaterialTagIn,
    MaterialTagOut,
)
from app.services.authorization import AuthorizationService
from app.services.materials import MaterialService

router = APIRouter(prefix="/materials", tags=["materials"])

_CHUNK = 64 * 1024


def _service(db: DbSession, context) -> MaterialService:
    return MaterialService(cast(AsyncSession, db), context)


async def _read_upload(upload: UploadFile) -> tuple[bytes, str]:
    filename = upload.filename or "image"
    chunks: list[bytes] = []
    size = 0
    limit = settings.material_max_upload_bytes
    while True:
        chunk = await upload.read(_CHUNK)
        if not chunk:
            break
        size += len(chunk)
        if size > limit:
            raise AppError(
                f"文件超过 {settings.material_max_upload_mb}MB 上传限制",
                code=40091,
                status_code=400,
            )
        chunks.append(chunk)
    return b"".join(chunks), filename


def _content_disposition(filename: str, *, download: bool) -> str:
    kind = "attachment" if download else "inline"
    ascii_name = filename.encode("ascii", "ignore").decode() or "file"
    return f"{kind}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"


def _file_response(filename: str, mime_type: str, payload: Path | bytes, *, download: bool) -> Response:
    headers = {"Content-Disposition": _content_disposition(filename, download=download)}
    if isinstance(payload, Path):
        return FileResponse(
            payload,
            media_type=mime_type,
            filename=filename,
            content_disposition_type="attachment" if download else "inline",
            headers=headers,
        )
    return Response(content=payload, media_type=mime_type, headers=headers)


@router.get("/nav", response_model=ApiResponse[MaterialNavOut])
async def material_nav(context: MaterialReadContext, db: DbSession):
    return ok(await _service(db, context).nav())


@router.get("/folders", response_model=ApiResponse[list[MaterialFolderOut]])
async def list_folders(context: MaterialReadContext, db: DbSession):
    return ok((await _service(db, context).nav()).folders)


@router.post("/folders", response_model=ApiResponse[MaterialFolderOut])
async def create_folder(payload: MaterialFolderIn, context: MaterialUpdateContext, db: DbSession):
    return ok(await _service(db, context).create_folder(payload.name), "已创建分类")


@router.patch("/folders/{folder_id}", response_model=ApiResponse[MaterialFolderOut])
async def rename_folder(
    folder_id: int, payload: MaterialFolderIn, context: MaterialUpdateContext, db: DbSession
):
    return ok(await _service(db, context).rename_folder(folder_id, payload.name))


@router.delete("/folders/{folder_id}", response_model=ApiResponse[None])
async def delete_folder(folder_id: int, context: MaterialDeleteContext, db: DbSession):
    await _service(db, context).delete_folder(folder_id)
    return ok(None, "已删除分类")


@router.get("/tags", response_model=ApiResponse[list[MaterialTagOut]])
async def list_tags(context: MaterialReadContext, db: DbSession):
    return ok((await _service(db, context).nav()).tags)


@router.post("/tags", response_model=ApiResponse[MaterialTagOut])
async def create_tag(payload: MaterialTagIn, context: MaterialUpdateContext, db: DbSession):
    return ok(await _service(db, context).create_tag(payload.name))


@router.delete("/tags/{tag_id}", response_model=ApiResponse[None])
async def delete_tag(tag_id: int, context: MaterialDeleteContext, db: DbSession):
    await _service(db, context).delete_tag(tag_id)
    return ok(None, "已删除标签")


@router.post("/batch", response_model=ApiResponse[MaterialBatchOut])
async def batch_materials(payload: MaterialBatchIn, context: MaterialReadContext, db: DbSession):
    if payload.action in {"delete", "purge"}:
        AuthorizationService().require_all(
            context, (PermissionCode.COPILOT_MATERIAL_READ, PermissionCode.COPILOT_MATERIAL_DELETE)
        )
    elif payload.action in {"move", "restore"}:
        AuthorizationService().require_all(
            context, (PermissionCode.COPILOT_MATERIAL_READ, PermissionCode.COPILOT_MATERIAL_UPDATE)
        )
    elif payload.action == "download":
        raise AppError("请使用批量下载接口", code=40095, status_code=400)
    return ok(await _service(db, context).batch(payload.action, payload.ids, folder_id=payload.folder_id))


@router.post("/batch-download")
async def batch_download(payload: MaterialBatchIn, context: MaterialReadContext, db: DbSession):
    filename, data = await _service(db, context).zip_download(payload.ids)
    return _file_response(filename, "application/zip", data, download=True)


@router.post("", response_model=ApiResponse[MaterialOut])
async def upload_material(
    context: MaterialUploadContext,
    db: DbSession,
    file: Annotated[UploadFile, File()],
    name: Annotated[str | None, Form()] = None,
    folder_id: Annotated[int | None, Form()] = None,
    tags: Annotated[str | None, Form()] = None,
):
    payload, filename = await _read_upload(file)
    tag_names = [item.strip() for item in (tags or "").split(",") if item.strip()]
    return ok(
        await _service(db, context).upload(
            payload,
            filename=filename,
            name=name,
            folder_id=folder_id,
            tags=tag_names or None,
        ),
        "上传完成",
    )


@router.get("", response_model=ApiResponse[MaterialListOut])
async def list_materials(
    context: MaterialReadContext,
    db: DbSession,
    page: int = Query(1, ge=1),
    page_size: int = Query(24, ge=1, le=100),
    status: str = Query("ACTIVE"),
    folder_id: int | None = Query(default=None),
    uncategorized: bool = Query(False),
    source_type: str | None = Query(default=None),
    mime_type: str | None = Query(default=None),
    tag_id: int | None = Query(default=None),
    favorite_only: bool = Query(False),
    q: str | None = Query(default=None),
    sort: str = Query("created_at_desc"),
):
    return ok(
        await _service(db, context).list_materials(
            page=page,
            page_size=page_size,
            status=status,
            folder_id=folder_id,
            uncategorized=uncategorized,
            source_type=source_type,
            mime_type=mime_type,
            tag_id=tag_id,
            favorite_only=favorite_only,
            keyword=q,
            sort=sort,
        )
    )


@router.get("/{material_id}", response_model=ApiResponse[MaterialOut])
async def get_material(material_id: int, context: MaterialReadContext, db: DbSession):
    return ok(await _service(db, context).get(material_id, include_deleted=True))


@router.patch("/{material_id}", response_model=ApiResponse[MaterialOut])
async def patch_material(
    material_id: int, payload: MaterialPatch, context: MaterialUpdateContext, db: DbSession
):
    return ok(
        await _service(db, context).patch(
            material_id,
            name=payload.name,
            folder_id=payload.folder_id,
            clear_folder=payload.clear_folder,
            tags=payload.tags,
        )
    )


@router.delete("/{material_id}", response_model=ApiResponse[MaterialOut])
async def delete_material(material_id: int, context: MaterialDeleteContext, db: DbSession):
    return ok(await _service(db, context).soft_delete(material_id), "已移入回收站")


@router.post("/{material_id}/restore", response_model=ApiResponse[MaterialOut])
async def restore_material(material_id: int, context: MaterialUpdateContext, db: DbSession):
    return ok(await _service(db, context).restore(material_id), "已恢复")


@router.delete("/{material_id}/purge", response_model=ApiResponse[None])
async def purge_material(material_id: int, context: MaterialDeleteContext, db: DbSession):
    await _service(db, context).purge(material_id)
    return ok(None, "已永久删除")


@router.post("/{material_id}/favorite", response_model=ApiResponse[MaterialOut])
async def favorite_material(material_id: int, context: MaterialReadContext, db: DbSession):
    return ok(await _service(db, context).favorite(material_id, enabled=True))


@router.delete("/{material_id}/favorite", response_model=ApiResponse[MaterialOut])
async def unfavorite_material(material_id: int, context: MaterialReadContext, db: DbSession):
    return ok(await _service(db, context).favorite(material_id, enabled=False))


@router.get("/{material_id}/preview")
async def preview_material(
    material_id: int,
    context: MaterialReadContext,
    db: DbSession,
    original: bool = Query(False),
):
    filename, mime_type, payload = await _service(db, context).preview_path(
        material_id, original=original
    )
    return _file_response(filename, mime_type, payload, download=False)


@router.get("/{material_id}/download")
async def download_material(material_id: int, context: MaterialReadContext, db: DbSession):
    filename, mime_type, payload = await _service(db, context).download_path(material_id)
    return _file_response(filename, mime_type, payload, download=True)
