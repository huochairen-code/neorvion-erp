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
    ImageProviderError,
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
)
from app.models.material import (
    Material,
    MaterialAudit,
    MaterialFavorite,
    MaterialFolder,
    MaterialSourceType,
    MaterialTag,
    MaterialTagRelation,
)
from app.schemas.creative import CreativeGenerateIn
from app.services.creative import CreativeRunner, CreativeService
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
                "copilot:material:read",
                "copilot:material:upload",
            }
        ),
        token_jti="creative-v2",
        token_version=1,
        authz_version=1,
    )


def _png() -> bytes:
    image = Image.new("RGB", (48, 32), color=(20, 90, 180))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class FakeProvider(ImageProvider):
    def __init__(self) -> None:
        self.submits = 0
        self.polls = 0
        self.submit_result = SubmitResult(
            outcome=SubmissionOutcome.ACCEPTED,
            provider_task_id="prov-1",
            provider_status=ProviderTaskStatus.PENDING,
            request_id="req-1",
        )
        self.view = ProviderTaskView(
            provider_task_id="prov-1",
            status=ProviderTaskStatus.SUCCEEDED,
            images=(ImageCandidate(index=0, url="https://dashscope-result-bj.oss-cn-beijing.aliyuncs.com/a.png"),),
            usage={"image_count": 1, "estimated": False},
            finished=True,
        )

    async def submit_generation(self, request: GenerationSubmit) -> SubmitResult:
        self.submits += 1
        return self.submit_result

    async def get_task(self, provider_task_id: str) -> ProviderTaskView:
        self.polls += 1
        return self.view

    async def submit_edit(self, request) -> SubmitResult:
        del request
        return await self.submit_generation(
            GenerationSubmit(model="wan2.6-t2i", prompt="edit", size="1280*1280", n=1)
        )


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
                    CreativeTaskEvent.__table__,
                    CreativeTaskInput.__table__,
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


@pytest.mark.asyncio
async def test_create_is_idempotent_and_isolated(db_engine, monkeypatch) -> None:
    monkeypatch.setattr("app.services.creative.enqueue_creative_task", _ok_enqueue)
    monkeypatch.setattr("app.services.creative.hit_generate_rate_limit", _no_rate)
    monkeypatch.setattr("app.core.config.settings.dashscope_api_key", "sk-test")
    session_a = _session(db_engine, 9201)
    session_b = _session(db_engine, 9202)
    await _wipe(session_a, 9201)
    await _wipe(session_b, 9202)
    try:
        service_a = CreativeService(session_a, _context(9201, 11), provider=FakeProvider())
        first = await service_a.create(
            CreativeGenerateIn(prompt="耳机主图", size="1280*1280", n=1, client_request_id="same-req-1")
        )
        second = await service_a.create(
            CreativeGenerateIn(prompt="耳机主图", size="1280*1280", n=1, client_request_id="same-req-1")
        )
        assert first.id == second.id
        service_b = CreativeService(session_b, _context(9202, 22), provider=FakeProvider())
        with pytest.raises(AppError) as missing:
            await service_b.get(first.id)
        assert missing.value.status_code == 404
    finally:
        await session_a.close()
        await session_b.close()


@pytest.mark.asyncio
async def test_runner_ingests_generated_image(db_engine, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("app.services.creative.enqueue_creative_task", _ok_enqueue)
    monkeypatch.setattr("app.services.creative.hit_generate_rate_limit", _no_rate)
    monkeypatch.setattr("app.core.config.settings.dashscope_api_key", "sk-test")
    png = _png()

    async def fake_download(url: str, **_kwargs) -> bytes:
        assert "aliyuncs.com" in url
        return png

    monkeypatch.setattr("app.services.creative.download_generated_image", fake_download)
    tenant_id = 9203
    session = _session(db_engine, tenant_id)
    await _wipe(session, tenant_id)
    storage = LocalStorageProvider(tmp_path, tenant_id=tenant_id)
    provider = FakeProvider()
    ctx = _context(tenant_id, 33)
    try:
        created = await CreativeService(session, ctx, provider=provider, storage=storage).create(
            CreativeGenerateIn(prompt="商品图", size="1280*1280", n=1, client_request_id="run-0001")
        )
        runner = CreativeRunner(session, ctx, "owner-a", provider=provider, storage=storage)
        still = await runner.tick(created.id)
        assert still is True
        assert provider.submits == 1
        done = await runner.tick(created.id)
        assert done is False
        row = await session.scalar(select(CreativeTask).where(CreativeTask.id == created.id))
        assert row is not None
        assert row.status == CreativeTaskStatus.SUCCEEDED
        assert row.provider_task_id == "prov-1"
        material = await session.scalar(select(Material).where(Material.tenant_id == tenant_id))
        assert material is not None
        assert material.source_type == MaterialSourceType.AI_GENERATED
        link = await session.scalar(select(CreativeTaskResult).where(CreativeTaskResult.task_id == created.id))
        assert link is not None
        assert link.material_id == material.id
        again = await runner.tick(created.id)
        assert again is False
        assert provider.submits == 1
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_unknown_submission_does_not_resubmit(db_engine, monkeypatch) -> None:
    monkeypatch.setattr("app.services.creative.enqueue_creative_task", _ok_enqueue)
    monkeypatch.setattr("app.services.creative.hit_generate_rate_limit", _no_rate)
    monkeypatch.setattr("app.core.config.settings.dashscope_api_key", "sk-test")
    provider = FakeProvider()

    async def boom(_request: GenerationSubmit) -> SubmitResult:
        provider.submits += 1
        raise ImageProviderError("timeout", code="ReadTimeout", unknown_submission=True)

    provider.submit_generation = boom  # type: ignore[method-assign]
    tenant_id = 9204
    session = _session(db_engine, tenant_id)
    await _wipe(session, tenant_id)
    ctx = _context(tenant_id, 44)
    try:
        created = await CreativeService(session, ctx, provider=provider).create(
            CreativeGenerateIn(prompt="不确定提交", size="1280*1280", n=1, client_request_id="unknown-1")
        )
        runner = CreativeRunner(session, ctx, "owner-b", provider=provider)
        await runner.tick(created.id)
        row = await session.scalar(select(CreativeTask).where(CreativeTask.id == created.id))
        assert row is not None
        assert row.status == CreativeTaskStatus.SUBMISSION_UNKNOWN
        await runner.tick(created.id)
        row = await session.scalar(select(CreativeTask).where(CreativeTask.id == created.id))
        assert row is not None
        assert row.status == CreativeTaskStatus.SUBMISSION_UNKNOWN
        assert provider.submits == 1
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_missing_api_key_is_rejected(db_engine, monkeypatch) -> None:
    monkeypatch.setattr("app.services.creative.enqueue_creative_task", _ok_enqueue)
    monkeypatch.setattr("app.services.creative.hit_generate_rate_limit", _no_rate)
    monkeypatch.setattr("app.core.config.Settings.resolved_image_api_key", lambda self: "")
    tenant_id = 9205
    session = _session(db_engine, tenant_id)
    await _wipe(session, tenant_id)
    try:
        with pytest.raises(AppError) as missing:
            await CreativeService(session, _context(tenant_id, 55), provider=FakeProvider()).create(
                CreativeGenerateIn(prompt="缺密钥", size="1280*1280", n=1, client_request_id="nokey-1234")
            )
        assert missing.value.code == 40083
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_download_failure_does_not_resubmit(db_engine, monkeypatch) -> None:
    monkeypatch.setattr("app.services.creative.enqueue_creative_task", _ok_enqueue)
    monkeypatch.setattr("app.services.creative.hit_generate_rate_limit", _no_rate)
    monkeypatch.setattr("app.core.config.settings.dashscope_api_key", "sk-test")

    async def boom_download(_url: str, **_kwargs) -> bytes:
        raise AppError("下载生成图片失败", code=50271, status_code=502)

    monkeypatch.setattr("app.services.creative.download_generated_image", boom_download)
    tenant_id = 9206
    session = _session(db_engine, tenant_id)
    await _wipe(session, tenant_id)
    provider = FakeProvider()
    ctx = _context(tenant_id, 66)
    try:
        created = await CreativeService(session, ctx, provider=provider).create(
            CreativeGenerateIn(prompt="下载失败", size="1280*1280", n=1, client_request_id="dl-fail-1")
        )
        runner = CreativeRunner(session, ctx, "owner-c", provider=provider)
        await runner.tick(created.id)
        await runner.tick(created.id)
        row = await session.scalar(select(CreativeTask).where(CreativeTask.id == created.id))
        assert row is not None
        assert row.status == CreativeTaskStatus.FAILED
        assert row.error_code == "ImportFailed"
        assert provider.submits == 1
        material = await session.scalar(select(Material).where(Material.tenant_id == tenant_id))
        assert material is None
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_second_worker_skips_leased_task(db_engine, monkeypatch) -> None:
    monkeypatch.setattr("app.services.creative.enqueue_creative_task", _ok_enqueue)
    monkeypatch.setattr("app.services.creative.hit_generate_rate_limit", _no_rate)
    monkeypatch.setattr("app.core.config.settings.dashscope_api_key", "sk-test")
    tenant_id = 9207
    session = _session(db_engine, tenant_id)
    await _wipe(session, tenant_id)
    provider = FakeProvider()
    ctx = _context(tenant_id, 77)
    try:
        created = await CreativeService(session, ctx, provider=provider).create(
            CreativeGenerateIn(prompt="租约", size="1280*1280", n=1, client_request_id="lease-1234")
        )
        first = CreativeRunner(session, ctx, "owner-d", provider=provider)
        await first.tick(created.id)
        assert provider.submits == 1
        second = CreativeRunner(session, ctx, "owner-e", provider=provider)
        still = await second.tick(created.id)
        assert still is True
        assert provider.submits == 1
    finally:
        await session.close()


async def _ok_enqueue(*_args, **_kwargs) -> bool:
    return True


async def _no_rate(*_args, **_kwargs) -> bool:
    return False
