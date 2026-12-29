from __future__ import annotations

import os
from io import BytesIO
from pathlib import Path

import pytest
from app.core.exceptions import AppError
from app.core.tenant import TenantContext
from app.models.material import (
    Material,
    MaterialAudit,
    MaterialFavorite,
    MaterialFolder,
    MaterialSourceType,
    MaterialStatus,
    MaterialTag,
    MaterialTagRelation,
)
from app.services.materials import MaterialService
from app.storage.keys import build_material_keys
from app.storage.local import LocalStorageProvider
from neorvion_db import TenantAsyncSession
from PIL import Image
from sqlalchemy import delete, select
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import create_async_engine

_MATERIAL_TABLES = (
    MaterialFolder.__table__,
    MaterialTag.__table__,
    Material.__table__,
    MaterialTagRelation.__table__,
    MaterialFavorite.__table__,
    MaterialAudit.__table__,
)


def _integration_url() -> str:
    url = os.getenv("COPILOT_TEST_DATABASE_URL", os.getenv("DATABASE_URL", "")).strip()
    if not url:
        pytest.skip("未配置 COPILOT_TEST_DATABASE_URL，跳过素材 PostgreSQL 集成测试")
    name = make_url(url).database or ""
    if not name.endswith("_test"):
        pytest.fail("素材集成测试必须指向名称以 _test 结尾的专用数据库")
    return url


def _context(tenant_id: int, user_id: int, extra: set[str] | None = None) -> TenantContext:
    permissions = {
        "copilot:use",
        "copilot:material:read",
        "copilot:material:upload",
        "copilot:material:update",
        "copilot:material:delete",
        *(extra or ()),
    }
    return TenantContext(
        user_id=user_id,
        tenant_id=tenant_id,
        member_id=1,
        is_owner=False,
        role="OPERATOR",
        role_codes=("OPERATOR",),
        permission_codes=frozenset(permissions),
        token_jti="material-v1",
        token_version=1,
        authz_version=1,
    )


def _png(size: tuple[int, int] = (48, 32), color: tuple[int, int, int] = (20, 90, 180)) -> bytes:
    image = Image.new("RGB", size, color=color)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _jpeg() -> bytes:
    image = Image.new("RGB", (40, 30), color=(200, 40, 40))
    buffer = BytesIO()
    image.save(buffer, format="JPEG")
    return buffer.getvalue()


def _webp() -> bytes:
    image = Image.new("RGB", (36, 36), color=(40, 160, 80))
    buffer = BytesIO()
    image.save(buffer, format="WEBP")
    return buffer.getvalue()


@pytest.fixture
async def db_engine():
    url = _integration_url()
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:

            def _create_material_tables(sync_conn) -> None:
                for table in _MATERIAL_TABLES:
                    table.create(sync_conn, checkfirst=True)

            await connection.run_sync(_create_material_tables)
        yield engine
    except OperationalError as exc:
        await engine.dispose()
        pytest.skip(f"无法连接素材测试库: {exc}")
    finally:
        await engine.dispose()


async def _wipe_tenant(session, tenant_id: int) -> None:
    await session.execute(delete(MaterialAudit).where(MaterialAudit.tenant_id == tenant_id))
    await session.execute(delete(MaterialFavorite).where(MaterialFavorite.tenant_id == tenant_id))
    await session.execute(delete(MaterialTagRelation).where(MaterialTagRelation.tenant_id == tenant_id))
    await session.execute(delete(Material).where(Material.tenant_id == tenant_id))
    await session.execute(delete(MaterialTag).where(MaterialTag.tenant_id == tenant_id))
    await session.execute(delete(MaterialFolder).where(MaterialFolder.tenant_id == tenant_id))
    await session.commit()


def _session(engine, tenant_id: int):
    from app.db.isolation import REGISTRY

    return TenantAsyncSession(
        tenant_id, registry=REGISTRY, bind=engine, expire_on_commit=False, autoflush=False
    )


@pytest.mark.asyncio
async def test_upload_list_preview_favorite_trash_purge(db_engine, tmp_path: Path) -> None:
    tenant_id = 9101
    session = _session(db_engine, tenant_id)
    await _wipe_tenant(session, tenant_id)
    storage = LocalStorageProvider(tmp_path, tenant_id=tenant_id)
    ctx = _context(tenant_id, 41)
    service = MaterialService(session, ctx, storage=storage)
    try:
        png = await service.upload(_png(), filename="demo.png", name="示例图", tags=["主图"])
        assert png.width == 48
        assert png.height == 32
        assert png.source_type == MaterialSourceType.UPLOAD
        assert png.file_size > 0
        jpeg = await service.upload(_jpeg(), filename="photo.jpg")
        webp = await service.upload(_webp(), filename="icon.webp")
        assert jpeg.mime_type == "image/jpeg"
        assert webp.mime_type == "image/webp"

        listed = await service.list_materials(page=1, page_size=20)
        assert listed.total == 3
        nav = await service.nav()
        assert nav.total_active == 3

        preview_name, mime, payload = await service.preview_path(png.id)
        assert mime == "image/webp"
        assert payload

        await service.favorite(png.id, enabled=True)
        favs = await service.list_materials(page=1, page_size=20, favorite_only=True)
        assert favs.total == 1
        await service.favorite(png.id, enabled=False)

        folder = await service.create_folder("商品主图")
        empty_nav = await service.nav()
        assert any(item.id == folder.id and item.material_count == 0 for item in empty_nav.folders)
        moved = await service.patch(png.id, folder_id=folder.id, tags=["主图", "夏季"])
        assert moved.folder_id == folder.id
        assert {item.name for item in moved.tags} == {"主图", "夏季"}

        await service.soft_delete(png.id)
        trash = await service.list_materials(page=1, page_size=20, status=MaterialStatus.DELETED)
        assert trash.total == 1
        restored = await service.restore(png.id)
        assert restored.status == MaterialStatus.ACTIVE

        await service.soft_delete(png.id)
        object_key = (await session.scalar(select(Material).where(Material.id == png.id))).object_key
        assert storage.exists(object_key)
        await service.purge(png.id)
        assert not storage.exists(object_key)
        gone = await session.scalar(select(Material).where(Material.id == png.id))
        assert gone is None
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_tenant_isolation_and_missing_file(db_engine, tmp_path: Path) -> None:
    storage_a = LocalStorageProvider(tmp_path, tenant_id=9102)
    storage_b = LocalStorageProvider(tmp_path, tenant_id=9103)
    session_a = _session(db_engine, 9102)
    session_b = _session(db_engine, 9103)
    await _wipe_tenant(session_a, 9102)
    await _wipe_tenant(session_b, 9103)
    try:
        service_a = MaterialService(session_a, _context(9102, 11), storage=storage_a)
        service_b = MaterialService(session_b, _context(9103, 22), storage=storage_b)
        created = await service_a.upload(_png(color=(1, 2, 3)), filename="a.png", name="租户A")
        with pytest.raises(AppError) as missing:
            await service_b.get(created.id)
        assert missing.value.status_code == 404
        with pytest.raises(AppError):
            await service_b.download_path(created.id)

        orphan = await service_a.upload(_png(color=(9, 9, 9)), filename="orphan.png")
        row = await session_a.scalar(select(Material).where(Material.id == orphan.id))
        assert row is not None
        storage_a.delete(row.object_key)
        storage_a.delete(row.thumbnail_object_key)
        detail = await service_a.get(orphan.id, include_deleted=True)
        assert detail.file_available is False
        with pytest.raises(AppError) as lost:
            await service_a.download_path(orphan.id)
        assert lost.value.code == 40491
    finally:
        await session_a.close()
        await session_b.close()


@pytest.mark.asyncio
async def test_upload_rolls_back_files_when_db_commit_fails(db_engine, tmp_path: Path) -> None:
    tenant_id = 9104
    session = _session(db_engine, tenant_id)
    await _wipe_tenant(session, tenant_id)
    storage = LocalStorageProvider(tmp_path, tenant_id=tenant_id)
    service = MaterialService(session, _context(tenant_id, 77), storage=storage)

    async def boom():
        raise RuntimeError("simulated commit failure")

    service.session.commit = boom  # type: ignore[method-assign]
    before = list(tmp_path.rglob("*"))
    with pytest.raises(RuntimeError):
        await service.upload(_png(), filename="rollback.png")
    after = [path for path in tmp_path.rglob("*") if path.is_file()]
    assert after == [path for path in before if path.is_file()]
    await session.close()


@pytest.mark.asyncio
async def test_cannot_use_foreign_object_key(tmp_path: Path) -> None:
    storage = LocalStorageProvider(tmp_path, tenant_id=1)
    foreign, _thumb = build_material_keys(2, "png")
    with pytest.raises(AppError) as exc:
        storage.upload(foreign, b"x")
    assert exc.value.code == 40093
