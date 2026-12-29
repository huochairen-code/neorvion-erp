from __future__ import annotations

import os
from io import BytesIO
from pathlib import Path

import pytest
from app.core.exceptions import AppError
from app.core.tenant import TenantContext
from app.images.provider import ImageProvider
from app.images.types import (
    GenerationSubmit,
    ImageCandidate,
    ProviderTaskStatus,
    ProviderTaskView,
    SubmissionOutcome,
    SubmitResult,
)
from app.models.creative import (
    CreativeTask,
    CreativeTaskEvent,
    CreativeTaskInput,
    CreativeTaskResult,
    CreativeTaskStatus,
    CreativeTaskType,
)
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
from app.schemas.creative import CreativeEditIn
from app.services.creative import CreativeRunner, CreativeService
from app.services.materials import MaterialService
from app.storage.local import LocalStorageProvider
from neorvion_db import TenantAsyncSession
from PIL import Image
from sqlalchemy import delete, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import create_async_engine


def _integration_url() -> str:
    url = os.getenv("COPILOT_TEST_DATABASE_URL", os.getenv("DATABASE_URL", "")).strip()
    if not url:
        pytest.skip("未配置 COPILOT_TEST_DATABASE_URL，跳过创作 PostgreSQL 集成测试")
    name = make_url(url).database or ""
    if not name.endswith("_test"):
        pytest.fail("创作集成测试必须指向名称以 _test 结尾的专用数据库")
    return url


def _context(tenant_id: int, user_id: int) -> TenantContext:
    return TenantContext(
        user_id=user_id,
        tenant_id=tenant_id,
        member_id=1,
        is_owner=False,
        role="OPERATOR",
        role_codes=("OPERATOR",),
        permission_codes=frozenset(
            {
                "copilot:use",
                "copilot:creative:read",
                "copilot:creative:generate",
                "copilot:creative:edit",
                "copilot:material:read",
                "copilot:material:upload",
                "copilot:material:delete",
            }
        ),
        token_jti="creative-v3",
        token_version=1,
        authz_version=1,
    )


def _png(size: tuple[int, int] = (320, 240)) -> bytes:
    image = Image.new("RGB", size, color=(20, 90, 180))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class FakeProvider(ImageProvider):
    def __init__(self) -> None:
        self.submits = 0
        self.edit_images: tuple[str, ...] = ()
        self.view = ProviderTaskView(
            provider_task_id="edit-prov",
            status=ProviderTaskStatus.SUCCEEDED,
            images=(ImageCandidate(index=0, url="https://dashscope-result-bj.oss-cn-beijing.aliyuncs.com/e.png"),),
            finished=True,
        )

    async def submit_generation(self, request: GenerationSubmit) -> SubmitResult:
        self.submits += 1
        return SubmitResult(outcome=SubmissionOutcome.ACCEPTED, provider_task_id="edit-prov")

    async def submit_edit(self, request) -> SubmitResult:
        self.submits += 1
        self.edit_images = request.images
        return SubmitResult(outcome=SubmissionOutcome.ACCEPTED, provider_task_id="edit-prov")

    async def get_task(self, provider_task_id: str) -> ProviderTaskView:
        return self.view


@pytest.fixture
async def db_engine():
    url = _integration_url()
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:

            def _create(sync_conn) -> None:
                for table in (
                    MaterialFolder.__table__,
                    MaterialTag.__table__,
                    Material.__table__,
                    MaterialTagRelation.__table__,
                    MaterialFavorite.__table__,
                    MaterialAudit.__table__,
                    CreativeTask.__table__,
                    CreativeTaskResult.__table__,
                    CreativeTaskInput.__table__,
                    CreativeTaskEvent.__table__,
                ):
                    table.create(sync_conn, checkfirst=True)
                sync_conn.execute(text("ALTER TABLE copilot_creative_tasks DROP CONSTRAINT IF EXISTS ck_copilot_creative_tasks_type"))
                sync_conn.execute(
                    text(
                        "ALTER TABLE copilot_creative_tasks ADD CONSTRAINT ck_copilot_creative_tasks_type "
                        "CHECK (task_type IN ('IMAGE_GENERATION','IMAGE_EDIT'))"
                    )
                )

            await connection.run_sync(_create)
        yield engine
    except OperationalError as exc:
        await engine.dispose()
        pytest.skip(f"无法连接创作测试库: {exc}")
    finally:
        await engine.dispose()


def _session(engine, tenant_id: int):
    from app.db.isolation import REGISTRY

    return TenantAsyncSession(
        tenant_id, registry=REGISTRY, bind=engine, expire_on_commit=False, autoflush=False
    )


async def _wipe(session, tenant_id: int) -> None:
    await session.execute(delete(CreativeTaskEvent).where(CreativeTaskEvent.tenant_id == tenant_id))
    await session.execute(delete(CreativeTaskResult).where(CreativeTaskResult.tenant_id == tenant_id))
    await session.execute(delete(CreativeTaskInput).where(CreativeTaskInput.tenant_id == tenant_id))
    await session.execute(delete(CreativeTask).where(CreativeTask.tenant_id == tenant_id))
    await session.execute(delete(MaterialAudit).where(MaterialAudit.tenant_id == tenant_id))
    await session.execute(delete(Material).where(Material.tenant_id == tenant_id))
    await session.commit()


async def _ok_enqueue(*_args, **_kwargs) -> bool:
    return True


async def _no_rate(*_args, **_kwargs) -> bool:
    return False


@pytest.mark.asyncio
async def test_edit_ingests_new_material_and_keeps_original(db_engine, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("app.services.creative.enqueue_creative_task", _ok_enqueue)
    monkeypatch.setattr("app.services.creative.hit_generate_rate_limit", _no_rate)
    monkeypatch.setattr("app.core.config.settings.dashscope_api_key", "sk-test")
    png = _png()
    result_png = _png((400, 300))

    async def fake_download(url: str, **_kwargs) -> bytes:
        del url
        return result_png

    monkeypatch.setattr("app.services.creative.download_generated_image", fake_download)
    tenant_id = 9301
    session = _session(db_engine, tenant_id)
    await _wipe(session, tenant_id)
    storage = LocalStorageProvider(tmp_path, tenant_id=tenant_id)
    ctx = _context(tenant_id, 11)
    provider = FakeProvider()
    try:
        source = await MaterialService(session, ctx, storage=storage).ingest(
            png, filename="source.png", source_type=MaterialSourceType.UPLOAD, name="原图"
        )
        source_key = (await session.scalar(select(Material).where(Material.id == source.id))).object_key
        created = await CreativeService(session, ctx, provider=provider, storage=storage).create_edit(
            CreativeEditIn(
                prompt="换成白底",
                source_material_ids=[source.id],
                size="1K",
                n=1,
                client_request_id="edit-run-01",
            )
        )
        runner = CreativeRunner(session, ctx, "owner-e", provider=provider, storage=storage)
        await runner.tick(created.id)
        await runner.tick(created.id)
        row = await session.scalar(select(CreativeTask).where(CreativeTask.id == created.id))
        assert row is not None
        assert row.task_type == CreativeTaskType.IMAGE_EDIT
        assert row.status == CreativeTaskStatus.SUCCEEDED
        assert provider.submits == 1
        assert provider.edit_images[0].startswith("data:image/jpeg;base64,")
        inputs = list(await session.scalars(select(CreativeTaskInput).where(CreativeTaskInput.task_id == created.id)))
        assert [item.material_id for item in inputs] == [source.id]
        result = await session.scalar(select(Material).where(Material.source_type == MaterialSourceType.AI_EDITED))
        assert result is not None
        assert result.id != source.id
        original = await session.scalar(select(Material).where(Material.id == source.id))
        assert original.object_key == source_key
        assert original.status == MaterialStatus.ACTIVE
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_edit_preserves_reference_order_and_rejects_cross_tenant(db_engine, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("app.services.creative.enqueue_creative_task", _ok_enqueue)
    monkeypatch.setattr("app.services.creative.hit_generate_rate_limit", _no_rate)
    monkeypatch.setattr("app.core.config.settings.dashscope_api_key", "sk-test")
    session_a = _session(db_engine, 9302)
    session_b = _session(db_engine, 9303)
    await _wipe(session_a, 9302)
    await _wipe(session_b, 9303)
    storage = LocalStorageProvider(tmp_path, tenant_id=9302)
    ctx_a = _context(9302, 21)
    try:
        first = await MaterialService(session_a, ctx_a, storage=storage).ingest(
            _png(), filename="a.png", source_type=MaterialSourceType.UPLOAD, name="A"
        )
        second = await MaterialService(session_a, ctx_a, storage=storage).ingest(
            _png((360, 280)), filename="b.png", source_type=MaterialSourceType.UPLOAD, name="B"
        )
        created = await CreativeService(session_a, ctx_a, provider=FakeProvider(), storage=storage).create_edit(
            CreativeEditIn(
                prompt="融合",
                source_material_ids=[second.id, first.id],
                size="1K",
                n=1,
                client_request_id="edit-order-01",
            )
        )
        inputs = list(
            await session_a.scalars(
                select(CreativeTaskInput).where(CreativeTaskInput.task_id == created.id).order_by(CreativeTaskInput.input_index)
            )
        )
        assert [item.material_id for item in inputs] == [second.id, first.id]
        assert inputs[0].input_role == "PRIMARY"
        assert inputs[1].input_role == "REFERENCE"
        with pytest.raises(AppError) as missing:
            await CreativeService(session_b, _context(9303, 22), provider=FakeProvider()).create_edit(
                CreativeEditIn(
                    prompt="偷图",
                    source_material_ids=[first.id],
                    size="1K",
                    n=1,
                    client_request_id="edit-x-tenant",
                )
            )
        assert missing.value.status_code == 404
    finally:
        await session_a.close()
        await session_b.close()


@pytest.mark.asyncio
async def test_tiny_source_rejected_and_active_task_blocks_delete(db_engine, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("app.services.creative.enqueue_creative_task", _ok_enqueue)
    monkeypatch.setattr("app.services.creative.hit_generate_rate_limit", _no_rate)
    monkeypatch.setattr("app.core.config.settings.dashscope_api_key", "sk-test")
    tenant_id = 9304
    session = _session(db_engine, tenant_id)
    await _wipe(session, tenant_id)
    storage = LocalStorageProvider(tmp_path, tenant_id=tenant_id)
    ctx = _context(tenant_id, 31)
    try:
        tiny = await MaterialService(session, ctx, storage=storage).ingest(
            _png((48, 32)), filename="tiny.png", source_type=MaterialSourceType.UPLOAD, name="tiny"
        )
        with pytest.raises(AppError) as small:
            await CreativeService(session, ctx, provider=FakeProvider(), storage=storage).create_edit(
                CreativeEditIn(
                    prompt="放大",
                    source_material_ids=[tiny.id],
                    size="1K",
                    n=1,
                    client_request_id="edit-tiny-01",
                )
            )
        assert small.value.code == 40079
        source = await MaterialService(session, ctx, storage=storage).ingest(
            _png(), filename="ok.png", source_type=MaterialSourceType.UPLOAD, name="ok"
        )
        await CreativeService(session, ctx, provider=FakeProvider(), storage=storage).create_edit(
            CreativeEditIn(
                prompt="编辑中",
                source_material_ids=[source.id],
                size="1K",
                n=1,
                client_request_id="edit-active-01",
            )
        )
        with pytest.raises(AppError) as blocked:
            await MaterialService(session, ctx, storage=storage).soft_delete(source.id)
        assert blocked.value.code == 40973
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_missing_file_and_failed_edit_keep_original(db_engine, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("app.services.creative.enqueue_creative_task", _ok_enqueue)
    monkeypatch.setattr("app.services.creative.hit_generate_rate_limit", _no_rate)
    monkeypatch.setattr("app.core.config.settings.dashscope_api_key", "sk-test")
    tenant_id = 9305
    session = _session(db_engine, tenant_id)
    await _wipe(session, tenant_id)
    storage = LocalStorageProvider(tmp_path, tenant_id=tenant_id)
    ctx = _context(tenant_id, 41)
    try:
        missing = await MaterialService(session, ctx, storage=storage).ingest(
            _png(), filename="gone.png", source_type=MaterialSourceType.UPLOAD, name="gone"
        )
        missing_row = await session.scalar(select(Material).where(Material.id == missing.id))
        storage.delete(missing_row.object_key)
        with pytest.raises(AppError) as absent:
            await CreativeService(session, ctx, provider=FakeProvider(), storage=storage).create_edit(
                CreativeEditIn(
                    prompt="编辑",
                    source_material_ids=[missing.id],
                    size="1K",
                    n=1,
                    client_request_id="edit-missing-01",
                )
            )
        assert absent.value.status_code == 404
        source = await MaterialService(session, ctx, storage=storage).ingest(
            _png(), filename="keep.png", source_type=MaterialSourceType.UPLOAD, name="keep"
        )
        source_key = (await session.scalar(select(Material).where(Material.id == source.id))).object_key
        provider = FakeProvider()

        async def reject(request) -> SubmitResult:
            del request
            return SubmitResult(
                outcome=SubmissionOutcome.REJECTED,
                error_code="Rejected",
                error_message="供应商拒绝",
            )

        provider.submit_edit = reject  # type: ignore[method-assign]
        created = await CreativeService(session, ctx, provider=provider, storage=storage).create_edit(
            CreativeEditIn(
                prompt="失败也保留",
                source_material_ids=[source.id],
                size="1K",
                n=1,
                client_request_id="edit-fail-01",
            )
        )
        await CreativeRunner(session, ctx, "owner-fail", provider=provider, storage=storage).tick(created.id)
        row = await session.scalar(select(CreativeTask).where(CreativeTask.id == created.id))
        assert row.status == CreativeTaskStatus.FAILED
        original = await session.scalar(select(Material).where(Material.id == source.id))
        assert original.object_key == source_key
        assert original.status == MaterialStatus.ACTIVE
        edited = await session.scalar(select(Material).where(Material.source_type == MaterialSourceType.AI_EDITED))
        assert edited is None
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_continue_edit_builds_lineage_branch(db_engine, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("app.services.creative.enqueue_creative_task", _ok_enqueue)
    monkeypatch.setattr("app.services.creative.hit_generate_rate_limit", _no_rate)
    monkeypatch.setattr("app.core.config.settings.dashscope_api_key", "sk-test")
    png = _png()
    result_png = _png((400, 300))

    async def fake_download(url: str, **_kwargs) -> bytes:
        del url
        return result_png

    monkeypatch.setattr("app.services.creative.download_generated_image", fake_download)
    tenant_id = 9306
    session = _session(db_engine, tenant_id)
    await _wipe(session, tenant_id)
    storage = LocalStorageProvider(tmp_path, tenant_id=tenant_id)
    ctx = _context(tenant_id, 51)
    provider = FakeProvider()
    try:
        root = await MaterialService(session, ctx, storage=storage).ingest(
            png, filename="root.png", source_type=MaterialSourceType.UPLOAD, name="root"
        )
        first = await CreativeService(session, ctx, provider=provider, storage=storage).create_edit(
            CreativeEditIn(
                prompt="森林背景",
                source_material_ids=[root.id],
                size="1K",
                n=1,
                client_request_id="edit-line-01",
            )
        )
        runner = CreativeRunner(session, ctx, "owner-l", provider=provider, storage=storage)
        await runner.tick(first.id)
        await runner.tick(first.id)
        first_result = await session.scalar(
            select(CreativeTaskResult).where(CreativeTaskResult.task_id == first.id)
        )
        assert first_result is not None
        child = await session.scalar(select(Material).where(Material.id == first_result.material_id))
        assert child is not None
        second = await CreativeService(session, ctx, provider=provider, storage=storage).create_edit(
            CreativeEditIn(
                prompt="暖光风格",
                source_material_ids=[child.id],
                size="1K",
                n=1,
                client_request_id="edit-line-02",
            )
        )
        await runner.tick(second.id)
        await runner.tick(second.id)
        tree = await CreativeService(session, ctx, provider=provider, storage=storage).lineage(child.id)
        assert [item.material_id for item in tree.ancestors] == [root.id]
        assert len(tree.derivatives) == 1
        sibling = await CreativeService(session, ctx, provider=provider, storage=storage).create_edit(
            CreativeEditIn(
                prompt="纯白背景",
                source_material_ids=[root.id],
                size="1K",
                n=1,
                client_request_id="edit-line-03",
            )
        )
        await runner.tick(sibling.id)
        await runner.tick(sibling.id)
        root_tree = await CreativeService(session, ctx, provider=provider, storage=storage).lineage(root.id)
        assert len(root_tree.derivatives) == 2
        assert (await session.scalar(select(Material).where(Material.id == root.id))).status == MaterialStatus.ACTIVE
    finally:
        await session.close()
