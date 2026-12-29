from __future__ import annotations

import json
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
from app.models.advertising import AdvertisingProject, AdvertisingRevision, AdvertisingStatus
from app.models.creative import (
    CreativeTask,
    CreativeTaskEvent,
    CreativeTaskInput,
    CreativeTaskResult,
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
from app.schemas.advertising import AdvertisingPlanPatch, AdvertisingProjectIn
from app.services.advertising import AdvertisingService
from app.services.advertising_plan import AdvertisingPlanner
from app.services.creative import CreativeRunner, CreativeService
from app.services.materials import MaterialService
from app.storage.local import LocalStorageProvider
from neorvion_db import TenantAsyncSession
from PIL import Image
from sqlalchemy import delete, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import create_async_engine
from tests.test_v4_advertising import VALID_PLAN, JsonAdapter


def _integration_url() -> str:
    url = os.getenv("COPILOT_TEST_DATABASE_URL", os.getenv("DATABASE_URL", "")).strip()
    if not url:
        pytest.skip("未配置 COPILOT_TEST_DATABASE_URL，跳过广告 PostgreSQL 集成测试")
    name = make_url(url).database or ""
    if not name.endswith("_test"):
        pytest.fail("广告集成测试必须指向名称以 _test 结尾的专用数据库")
    return url


def _context(tenant_id: int, user_id: int, extra: set[str] | None = None) -> TenantContext:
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
                "copilot:advertising:read",
                "copilot:advertising:create",
                "copilot:advertising:update",
                "copilot:creative:read",
                "copilot:creative:generate",
                "copilot:creative:edit",
                "copilot:material:read",
                "copilot:material:upload",
                "product:read",
                *(extra or ()),
            }
        ),
        token_jti="ads-v4",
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
        self.edits = 0
        self.view = ProviderTaskView(
            provider_task_id="ad-prov",
            status=ProviderTaskStatus.SUCCEEDED,
            images=(ImageCandidate(index=0, url="https://dashscope-result-bj.oss-cn-beijing.aliyuncs.com/ad.png"),),
            finished=True,
        )

    async def submit_generation(self, request: GenerationSubmit) -> SubmitResult:
        self.submits += 1
        del request
        return SubmitResult(outcome=SubmissionOutcome.ACCEPTED, provider_task_id="ad-prov")

    async def submit_edit(self, request) -> SubmitResult:
        self.edits += 1
        del request
        return SubmitResult(outcome=SubmissionOutcome.ACCEPTED, provider_task_id="ad-prov")

    async def get_task(self, provider_task_id: str) -> ProviderTaskView:
        del provider_task_id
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
                    CreativeTaskEvent.__table__,
                    CreativeTaskInput.__table__,
                    AdvertisingProject.__table__,
                    AdvertisingRevision.__table__,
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
        pytest.skip(f"无法连接广告测试库: {exc}")
    finally:
        await engine.dispose()


def _session(engine, tenant_id: int):
    from app.db.isolation import REGISTRY

    return TenantAsyncSession(tenant_id, registry=REGISTRY, bind=engine, expire_on_commit=False, autoflush=False)


async def _wipe(session, tenant_id: int) -> None:
    await session.execute(delete(AdvertisingRevision).where(AdvertisingRevision.tenant_id == tenant_id))
    await session.execute(delete(AdvertisingProject).where(AdvertisingProject.tenant_id == tenant_id))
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


class FakeErp:
    def __init__(self, detail: dict | None = None) -> None:
        self.detail = detail or {
            "id": 101,
            "tenant_id": 9401,
            "name": "Demo Earbuds",
            "code": "EB-1",
            "brand_name": "Neo",
            "category_name": "Audio",
            "description": "wireless earbuds",
            "status": "ACTIVE",
            "skus": [{"id": 201, "sku_code": "EB-1-BLK", "name": "Black", "spec_values": {"color": "black"}}],
        }
        self.calls: list[str] = []

    async def get(self, path: str, **_kwargs):
        self.calls.append(path)
        if path.endswith("/101"):
            return self.detail
        raise AppError("ERP 数据不存在或无权访问", code=40470, status_code=404)


@pytest.mark.asyncio
async def test_manual_plan_does_not_create_image_until_confirm(db_engine, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("app.services.creative.enqueue_creative_task", _ok_enqueue)
    monkeypatch.setattr("app.services.creative.hit_generate_rate_limit", _no_rate)
    monkeypatch.setattr("app.core.config.settings.dashscope_api_key", "sk-test")
    tenant_id = 9401
    session = _session(db_engine, tenant_id)
    await _wipe(session, tenant_id)
    ctx = _context(tenant_id, 11)
    provider = FakeProvider()
    planner = AdvertisingPlanner(adapter=JsonAdapter(json.dumps(VALID_PLAN)))
    service = AdvertisingService(session, ctx, planner=planner, creative=CreativeService(session, ctx, provider=provider))
    try:
        created = await service.create(AdvertisingProjectIn(source_type="MANUAL", product_name="earbuds", description="wireless"))
        assert created.status == AdvertisingStatus.DRAFT
        assert created.product_snapshot["product_name"] == "earbuds"
        planned = await service.generate_plan(created.id)
        assert planned.status == AdvertisingStatus.PLAN_READY
        assert planned.current_revision and planned.current_revision.plan.headline == "Stay charged"
        assert provider.submits == 0
        patched = await service.patch_plan(created.id, AdvertisingPlanPatch(headline="Travel ready"))
        assert patched.current_revision and patched.current_revision.plan.headline == "Travel ready"
        confirmed = await service.confirm_images(created.id)
        assert confirmed.status == AdvertisingStatus.IMAGE_GENERATING
        assert confirmed.current_revision and confirmed.current_revision.creative_task_id
        again = await service.confirm_images(created.id)
        assert again.current_revision.creative_task_id == confirmed.current_revision.creative_task_id
        assert provider.submits == 0
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_erp_snapshot_and_cross_tenant_product(db_engine, monkeypatch) -> None:
    monkeypatch.setattr("app.core.config.settings.dashscope_api_key", "sk-test")
    session = _session(db_engine, 9401)
    session_b = _session(db_engine, 9402)
    await _wipe(session, 9401)
    await _wipe(session_b, 9402)
    erp = FakeErp()
    service = AdvertisingService(
        session, _context(9401, 11), erp=erp, planner=AdvertisingPlanner(adapter=JsonAdapter("{}")), access_token="t"
    )
    other = AdvertisingService(
        session_b,
        _context(9402, 22),
        erp=FakeErp({"id": 101, "tenant_id": 9401, "name": "x"}),
        access_token="t",
    )
    try:
        created = await service.create(AdvertisingProjectIn(source_type="ERP", erp_product_id=101, erp_sku_id=201))
        assert created.product_snapshot["sku"]["sku_code"] == "EB-1-BLK"
        assert created.erp_product_id == 101
        with pytest.raises(AppError) as missing:
            await service.create(AdvertisingProjectIn(source_type="ERP", erp_product_id=999))
        assert missing.value.status_code == 404
        with pytest.raises(AppError) as cross:
            await other.create(AdvertisingProjectIn(source_type="ERP", erp_product_id=101))
        assert cross.value.status_code == 403
        denied_ctx = _context(9401, 11)
        denied = AdvertisingService(
            session,
            TenantContext(
                user_id=12,
                tenant_id=9401,
                member_id=1,
                is_owner=False,
                role="OPERATOR",
                role_codes=("OPERATOR",),
                permission_codes=frozenset(
                    {
                        "copilot:use",
                        "copilot:advertising:read",
                        "copilot:advertising:create",
                    }
                ),
                token_jti="ads-denied",
                token_version=1,
                authz_version=1,
            ),
            erp=erp,
            access_token="t",
        )
        del denied_ctx
        with pytest.raises(AppError) as noperm:
            await denied.create(AdvertisingProjectIn(source_type="ERP", erp_product_id=101))
        assert noperm.value.status_code == 403
    finally:
        await session.close()
        await session_b.close()


@pytest.mark.asyncio
async def test_reference_image_uses_edit_and_failed_image_keeps_copy(db_engine, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("app.services.creative.enqueue_creative_task", _ok_enqueue)
    monkeypatch.setattr("app.services.creative.hit_generate_rate_limit", _no_rate)
    monkeypatch.setattr("app.core.config.settings.dashscope_api_key", "sk-test")
    png = _png()
    result_png = _png((400, 300))

    async def fake_download(url: str, **_kwargs) -> bytes:
        del url
        return result_png

    monkeypatch.setattr("app.services.creative.download_generated_image", fake_download)
    tenant_id = 9403
    session = _session(db_engine, tenant_id)
    await _wipe(session, tenant_id)
    storage = LocalStorageProvider(tmp_path, tenant_id=tenant_id)
    ctx = _context(tenant_id, 31)
    provider = FakeProvider()
    planner = AdvertisingPlanner(adapter=JsonAdapter(json.dumps(VALID_PLAN)))
    try:
        material = await MaterialService(session, ctx, storage=storage).ingest(
            png, filename="ref.png", source_type=MaterialSourceType.UPLOAD, name="ref"
        )
        service = AdvertisingService(
            session,
            ctx,
            planner=planner,
            storage=storage,
            creative=CreativeService(session, ctx, provider=provider, storage=storage),
        )
        created = await service.create(
            AdvertisingProjectIn(source_type="MANUAL", product_name="earbuds", source_material_ids=[material.id], image_n=1)
        )
        await service.generate_plan(created.id, source_material_ids=[material.id])
        confirmed = await service.confirm_images(created.id)
        assert confirmed.current_revision and confirmed.current_revision.creative_task
        assert confirmed.current_revision.creative_task.task_type == "IMAGE_EDIT"
        assert provider.edits == 0
        assert provider.submits == 0
        runner = CreativeRunner(session, ctx, "owner-ad", provider=provider, storage=storage)
        await runner.tick(confirmed.current_revision.creative_task_id)
        await runner.tick(confirmed.current_revision.creative_task_id)
        assert provider.edits == 1
        assert provider.submits == 0
        synced = await service.get(created.id)
        assert synced.status == AdvertisingStatus.COMPLETED
        failed_provider = FakeProvider()

        async def reject(request) -> SubmitResult:
            del request
            return SubmitResult(outcome=SubmissionOutcome.REJECTED, error_code="Rejected", error_message="no")

        failed_provider.submit_generation = reject  # type: ignore[method-assign]
        failed_provider.submit_edit = reject  # type: ignore[method-assign]
        fail_service = AdvertisingService(
            session,
            ctx,
            planner=planner,
            storage=storage,
            creative=CreativeService(session, ctx, provider=failed_provider, storage=storage),
        )
        other = await fail_service.create(AdvertisingProjectIn(source_type="MANUAL", product_name="case"))
        await fail_service.generate_plan(other.id)
        started = await fail_service.confirm_images(other.id)
        await CreativeRunner(session, ctx, "owner-f", provider=failed_provider, storage=storage).tick(
            started.current_revision.creative_task_id
        )
        after = await fail_service.get(other.id)
        assert after.current_revision and after.current_revision.plan.headline == "Stay charged"
        assert after.status == AdvertisingStatus.FAILED
        retried = await fail_service.retry_images(other.id)
        assert retried.current_revision and retried.current_revision.plan.headline == "Stay charged"
        assert retried.current_revision.creative_task_id != started.current_revision.creative_task_id
    finally:
        await session.close()
