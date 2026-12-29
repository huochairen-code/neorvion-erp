from __future__ import annotations

import json
import logging
from contextlib import nullcontext
from datetime import UTC, datetime
from io import BytesIO
from typing import Any
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.core.request_id import get_request_id
from app.core.tenant import TenantContext
from app.erp.client import ErpApiClient, get_erp_client
from app.images.sizes import WAN26_PRESETS
from app.models.advertising import (
    AdvertisingProject,
    AdvertisingRevision,
    AdvertisingSourceType,
    AdvertisingStatus,
)
from app.models.creative import CreativeEntryPoint, CreativeTaskStatus
from app.repositories.advertising import AdvertisingRepository
from app.schemas.advertising import (
    AdvertisingListOut,
    AdvertisingOptionsOut,
    AdvertisingPlan,
    AdvertisingPlanPatch,
    AdvertisingProjectIn,
    AdvertisingProjectOut,
    AdvertisingRevisionOut,
)
from app.schemas.creative import CreativeEditIn, CreativeGenerateIn, CreativeTaskOut
from app.services.advertising_plan import AdvertisingPlanner, deterministic_warnings
from app.services.creative import CreativeService
from app.services.materials import MaterialService
from app.storage.base import StorageProvider

logger = logging.getLogger(__name__)

_PLATFORMS = ("AMAZON", "META", "CUSTOM")
_MARKETS = ("US", "UK", "DE", "JP", "CN")
_LANGUAGES = ("en", "zh", "de", "ja")
_STYLES = ("lifestyle", "studio", "minimal", "premium")
_FORMS = ("product_ad", "social_post", "search_listing")
_RATIO_SIZE = {ratio: size for ratio, size in WAN26_PRESETS}


class AdvertisingService:
    """广告作品业务入口。未来 Agent Tool 应调用这里，而不是页面私有逻辑。"""

    def __init__(
        self,
        session: AsyncSession,
        context: TenantContext,
        *,
        request: Request | None = None,
        erp: ErpApiClient | None = None,
        planner: AdvertisingPlanner | None = None,
        storage: StorageProvider | None = None,
        creative: CreativeService | None = None,
        access_token: str | None = None,
    ) -> None:
        self.session = session
        self.context = context
        self.request = request
        self._access_token_override = access_token
        self.erp = erp or get_erp_client()
        self.planner = planner or AdvertisingPlanner()
        self.storage = storage
        self.repo = AdvertisingRepository(session, context.tenant_id)
        self.creative = creative or CreativeService(session, context, storage=storage)

    async def options(self) -> AdvertisingOptionsOut:
        return AdvertisingOptionsOut(
            platforms=[{"value": item, "label": item} for item in _PLATFORMS],
            markets=[{"value": item, "label": item} for item in _MARKETS],
            languages=[{"value": item, "label": item} for item in _LANGUAGES],
            styles=[{"value": item, "label": item} for item in _STYLES],
            forms=[{"value": item, "label": item} for item in _FORMS],
            note="平台预设只影响文案长度和风格，不代表已接入真实广告投放 API，也不能保证符合最新政策。",
        )

    async def search_products(self, *, q: str | None, page: int, page_size: int) -> Any:
        self._require_product_read()
        return await self.erp.get(
            "/api/v1/products",
            params={"q": q, "page": page, "page_size": min(50, page_size), "status": "ACTIVE"},
            access_token=self._access_token(),
            tenant_id=self.context.tenant_id,
            request_id=get_request_id() or "",
        )

    async def get_product(self, product_id: int) -> Any:
        self._require_product_read()
        return await self._fetch_product(product_id)

    async def create(self, payload: AdvertisingProjectIn) -> AdvertisingProjectOut:
        source = (payload.source_type or "MANUAL").upper()
        if source not in {AdvertisingSourceType.ERP, AdvertisingSourceType.MANUAL}:
            raise AppError("商品来源只能是 ERP 或手动输入", code=40084, status_code=400)
        snapshot = await self._build_snapshot(payload, source, refresh=True)
        name = (payload.name or snapshot.get("product_name") or "未命名广告").strip()[:180]
        platform = _choice(payload.platform, _PLATFORMS, "CUSTOM")
        image_n = max(1, min(4, payload.image_n or 1))
        ratio, size = _image_geometry(payload.image_ratio, payload.image_size, payload.source_material_ids)
        project = AdvertisingProject(
            tenant_id=self.context.tenant_id,
            created_by=self.context.user_id,
            name=name,
            source_type=source,
            erp_product_id=int(snapshot["product_id"]) if snapshot.get("product_id") else None,
            erp_sku_id=int(snapshot["sku_id"]) if snapshot.get("sku_id") else None,
            product_snapshot=snapshot,
            platform=platform,
            market=_choice(payload.market, _MARKETS, "US"),
            language=_choice(payload.language, _LANGUAGES, "en"),
            style=_choice(payload.style, _STYLES, "lifestyle"),
            form=_choice(payload.form, _FORMS, "product_ad"),
            extra_requirements=(payload.extra_requirements or "")[:2000],
            parameters={
                "source_material_ids": list(payload.source_material_ids or []),
                "image_ratio": ratio,
                "image_size": size,
                "image_n": image_n,
                "prompt_extend": payload.prompt_extend,
                "watermark": payload.watermark,
            },
            status=AdvertisingStatus.DRAFT,
            trace_id=get_request_id(),
        )
        self.session.add(project)
        await self.session.flush()
        revision = AdvertisingRevision(
            tenant_id=self.context.tenant_id,
            project_id=project.id,
            revision_index=1,
            plan={},
            plan_source="USER",
            source_material_ids=list(payload.source_material_ids or []),
            image_size=size,
            image_ratio=ratio,
            image_n=image_n,
            prompt_extend=payload.prompt_extend,
            watermark=payload.watermark,
        )
        self.session.add(revision)
        await self.session.flush()
        project.current_revision_id = revision.id
        await self.session.commit()
        await self.session.refresh(project)
        logger.info(
            "advertising project created id=%s source=%s product_id=%s",
            project.id,
            source,
            snapshot.get("product_id"),
        )
        return await self._to_out(project, include_revisions=True)

    async def get(self, project_id: int) -> AdvertisingProjectOut:
        project = await self._require(project_id)
        await self._sync_image_status(project)
        return await self._to_out(project, include_revisions=True)

    async def list_projects(self, *, page: int = 1, page_size: int = 20) -> AdvertisingListOut:
        page = max(1, page)
        page_size = min(50, max(1, page_size))
        rows, total = await self.repo.list_projects(page=page, page_size=page_size)
        items = [await self._to_out(row, include_revisions=False) for row in rows]
        return AdvertisingListOut(items=items, total=total, page=page, page_size=page_size)

    async def generate_plan(
        self,
        project_id: int,
        *,
        refresh_product: bool = False,
        source_material_ids: list[int] | None = None,
    ) -> AdvertisingProjectOut:
        project = await self._require(project_id)
        if refresh_product and project.source_type == AdvertisingSourceType.ERP:
            if not project.erp_product_id:
                raise AppError("缺少 ERP 商品引用，无法刷新资料", code=40084, status_code=400)
            payload = AdvertisingProjectIn(
                source_type="ERP",
                erp_product_id=project.erp_product_id,
                erp_sku_id=project.erp_sku_id,
            )
            project.product_snapshot = await self._build_snapshot(payload, AdvertisingSourceType.ERP, refresh=True)
        project.status = AdvertisingStatus.PLANNING
        project.error_code = None
        project.error_message = None
        await self.session.commit()
        try:
            with _advertising_span(
                "copilot.advertising.plan",
                project,
                extra={"advertising.refresh_product": refresh_product},
            ):
                plan, usage = await self.planner.generate(
                    snapshot=project.product_snapshot or {},
                    platform=project.platform,
                    market=project.market,
                    language=project.language,
                    style=project.style,
                    form=project.form,
                    extra_requirements=project.extra_requirements,
                )
        except AppError as exc:
            project.status = AdvertisingStatus.FAILED
            project.error_code = str(exc.code)
            project.error_message = exc.message[:500]
            await self.session.commit()
            raise
        current = await self._current_revision(project)
        if current is not None and current.confirmed_at is None and not current.plan:
            revision = current
            revision.plan = plan.model_dump()
            revision.plan_source = "LLM"
            revision.llm_model = str(usage.get("model_name") or "")
            revision.llm_usage = usage
            revision.warnings = plan.warnings
            if source_material_ids is not None:
                revision.source_material_ids = list(source_material_ids)
        else:
            revision = await self._new_revision(project, current, plan=plan, usage=usage, source_material_ids=source_material_ids)
        project.current_revision_id = revision.id
        project.status = AdvertisingStatus.PLAN_READY
        project.error_code = None
        project.error_message = None
        await self.session.commit()
        return await self._to_out(project, include_revisions=True)

    async def patch_plan(self, project_id: int, payload: AdvertisingPlanPatch) -> AdvertisingProjectOut:
        project = await self._require(project_id)
        revision = await self._current_revision(project)
        if revision is None:
            raise AppError("还没有广告方案可修改", code=40086, status_code=400)
        if revision.confirmed_at is not None or revision.creative_task_id:
            plan = AdvertisingPlan.model_validate(revision.plan or {})
            _apply_patch(plan, payload)
            revision = await self._new_revision(
                project,
                revision,
                plan=plan,
                usage=revision.llm_usage or {},
                source_material_ids=payload.source_material_ids,
                plan_source="USER",
            )
            project.current_revision_id = revision.id
            project.status = AdvertisingStatus.PLAN_READY
        else:
            plan = AdvertisingPlan.model_validate(revision.plan or {})
            _apply_patch(plan, payload)
            plan.warnings = deterministic_warnings(plan, snapshot=project.product_snapshot or {}, platform=project.platform)
            revision.plan = plan.model_dump()
            revision.plan_source = "USER"
            revision.warnings = plan.warnings
            if payload.source_material_ids is not None:
                revision.source_material_ids = list(payload.source_material_ids)
            if payload.image_n is not None:
                revision.image_n = max(1, min(4, payload.image_n))
            if payload.image_ratio or payload.image_size:
                revision.image_ratio, revision.image_size = _image_geometry(
                    payload.image_ratio or revision.image_ratio,
                    payload.image_size or revision.image_size,
                    revision.source_material_ids,
                )
            if payload.prompt_extend is not None:
                revision.prompt_extend = payload.prompt_extend
            if payload.watermark is not None:
                revision.watermark = payload.watermark
            if project.status == AdvertisingStatus.FAILED and revision.plan.get("headline"):
                project.status = AdvertisingStatus.PLAN_READY
        await self.session.commit()
        return await self._to_out(project, include_revisions=True)

    async def confirm_images(self, project_id: int) -> AdvertisingProjectOut:
        project = await self._require(project_id)
        revision = await self._current_revision(project)
        if revision is None or not (revision.plan or {}).get("image_prompt"):
            raise AppError("请先生成并确认广告方案", code=40086, status_code=400)
        if revision.creative_task_id:
            await self._sync_image_status(project)
            return await self._to_out(project, include_revisions=True)
        if not revision.image_client_request_id:
            revision.image_client_request_id = f"ad-{uuid4().hex}"
            await self.session.commit()
            await self.session.refresh(revision)
        plan = AdvertisingPlan.model_validate(revision.plan)
        material_ids = [int(item) for item in (revision.source_material_ids or []) if int(item) > 0]
        client_request_id = revision.image_client_request_id or f"ad-{uuid4().hex}"
        if material_ids:
            if "copilot:creative:edit" not in self.context.permission_codes:
                raise AppError("缺少图片编辑权限，无法按参考图生成广告图", code=40320, status_code=403)
            size = revision.image_size if revision.image_size in {"1K", "2K"} else "1K"
            task = await self.creative.create_edit(
                CreativeEditIn(
                    prompt=plan.image_prompt,
                    negative_prompt=plan.negative_prompt,
                    source_material_ids=material_ids,
                    size=size,
                    n=revision.image_n,
                    prompt_extend=revision.prompt_extend,
                    watermark=revision.watermark,
                    client_request_id=client_request_id,
                    entry_point=CreativeEntryPoint.ADVERTISING_PAGE,
                )
            )
        else:
            if "copilot:creative:generate" not in self.context.permission_codes:
                raise AppError("缺少生图权限，无法生成广告图", code=40320, status_code=403)
            size = revision.image_size if "*" in revision.image_size else _RATIO_SIZE.get(revision.image_ratio, "1280*1280")
            task = await self.creative.create(
                CreativeGenerateIn(
                    prompt=plan.image_prompt,
                    negative_prompt=plan.negative_prompt,
                    size=size,
                    ratio=revision.image_ratio,
                    n=revision.image_n,
                    prompt_extend=revision.prompt_extend,
                    watermark=revision.watermark,
                    client_request_id=client_request_id,
                    entry_point=CreativeEntryPoint.ADVERTISING_PAGE,
                )
            )
        await self.session.refresh(project)
        await self.session.refresh(revision)
        revision.creative_task_id = task.id
        revision.image_client_request_id = task.client_request_id
        revision.confirmed_at = datetime.now(UTC)
        project.status = AdvertisingStatus.IMAGE_GENERATING
        project.error_code = None
        project.error_message = None
        await self.session.commit()
        logger.info(
            "advertising confirmed project=%s revision=%s task=%s n=%s refs=%s",
            project.id,
            revision.id,
            task.id,
            revision.image_n,
            len(material_ids),
        )
        return await self._to_out(project, include_revisions=True)

    async def retry_images(self, project_id: int) -> AdvertisingProjectOut:
        project = await self._require(project_id)
        revision = await self._current_revision(project)
        if revision is None:
            raise AppError("没有可重试的广告方案", code=40086, status_code=400)
        if revision.creative_task_id:
            task = await self.creative.get(revision.creative_task_id)
            if task.status not in {
                CreativeTaskStatus.FAILED,
                CreativeTaskStatus.CANCELLED,
            }:
                raise AppError("当前图片任务尚未失败，不能重复提交收费生图", code=40975, status_code=409)
        revision.creative_task_id = None
        revision.image_client_request_id = None
        revision.confirmed_at = None
        project.status = AdvertisingStatus.PLAN_READY
        await self.session.commit()
        return await self.confirm_images(project_id)

    async def export_zip(self, project_id: int) -> tuple[str, bytes]:
        if "copilot:material:read" not in self.context.permission_codes:
            raise AppError("缺少素材读取权限，无法导出图片", code=40320, status_code=403)
        project = await self._require(project_id)
        await self._sync_image_status(project)
        revision = await self._current_revision(project)
        if revision is None:
            raise AppError("没有可导出的广告版本", code=40482, status_code=404)
        buffer = BytesIO()
        copy_doc = {
            "project_id": project.id,
            "revision_id": revision.id,
            "name": project.name,
            "platform": project.platform,
            "market": project.market,
            "language": project.language,
            "product_snapshot": _public_snapshot(project.product_snapshot or {}),
            "plan": revision.plan,
            "warnings": revision.warnings,
            "creative_task_id": revision.creative_task_id,
            "note": "组合预览中的文案未烧录进原始图片。平台预设不代表已接入投放 API。",
        }
        packed = 0
        with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
            archive.writestr("copy.json", json.dumps(copy_doc, ensure_ascii=False, indent=2))
            headline = str((revision.plan or {}).get("headline") or "")
            body = str((revision.plan or {}).get("primary_text") or "")
            archive.writestr("copy.txt", f"{headline}\n\n{body}\n")
            if revision.creative_task_id:
                task = await self.creative.get(revision.creative_task_id)
                materials = MaterialService(self.session, self.context, storage=self.storage)
                for item in task.results:
                    try:
                        _name, _mime, payload = await materials.download_path(item.material_id)
                    except AppError:
                        continue
                    data = payload if isinstance(payload, bytes) else payload.read_bytes()
                    archive.writestr(f"images/{item.material_id}_{item.name or 'ad'}.png", data)
                    packed += 1
        logger.info("advertising exported project=%s files=%s", project.id, packed)
        return f"ad-{project.id}-r{revision.revision_index}.zip", buffer.getvalue()

    async def _build_snapshot(
        self, payload: AdvertisingProjectIn, source: str, *, refresh: bool
    ) -> dict[str, Any]:
        captured = datetime.now(UTC).isoformat()
        if source == AdvertisingSourceType.ERP:
            if not payload.erp_product_id:
                raise AppError("请选择 ERP 商品", code=40084, status_code=400)
            self._require_product_read()
            detail = await self._fetch_product(int(payload.erp_product_id))
            sku = _pick_sku(detail, payload.erp_sku_id)
            return {
                "source_type": "ERP",
                "product_id": detail.get("id"),
                "sku_id": sku.get("id") if sku else None,
                "product_name": detail.get("name"),
                "code": detail.get("code"),
                "brand_name": detail.get("brand_name"),
                "category_name": detail.get("category_name"),
                "description": detail.get("description") or "",
                "status": detail.get("status"),
                "sku": sku,
                "captured_at": captured,
                "refreshed": refresh,
            }
        name = (payload.product_name or payload.name or "").strip()
        if not name:
            raise AppError("请填写商品名称", code=40084, status_code=400)
        return {
            "source_type": "MANUAL",
            "product_name": name[:180],
            "description": (payload.description or "")[:4000],
            "selling_points": (payload.selling_points or "")[:2000],
            "audience": (payload.audience or "")[:500],
            "extra": (payload.extra or "")[:2000],
            "captured_at": captured,
        }

    async def _fetch_product(self, product_id: int) -> dict[str, Any]:
        data = await self.erp.get(
            f"/api/v1/products/{product_id}",
            params=None,
            access_token=self._access_token(),
            tenant_id=self.context.tenant_id,
            request_id=get_request_id() or "",
        )
        if not isinstance(data, dict):
            raise AppError("ERP 商品资料无效", code=50271, status_code=502)
        if data.get("tenant_id") not in {None, self.context.tenant_id}:
            raise AppError("无权引用该商品", code=40370, status_code=403)
        return data

    async def _require(self, project_id: int) -> AdvertisingProject:
        row = await self.repo.get_project(project_id)
        if row is None:
            raise AppError("广告作品不存在", code=40482, status_code=404)
        return row

    async def _current_revision(self, project: AdvertisingProject) -> AdvertisingRevision | None:
        if project.current_revision_id:
            row = await self.repo.get_revision(project.current_revision_id)
            if row is not None:
                return row
        rows = await self.repo.revisions_for(project.id)
        return rows[0] if rows else None

    async def _new_revision(
        self,
        project: AdvertisingProject,
        previous: AdvertisingRevision | None,
        *,
        plan: AdvertisingPlan,
        usage: dict[str, Any],
        source_material_ids: list[int] | None,
        plan_source: str = "LLM",
    ) -> AdvertisingRevision:
        index = await self.repo.next_index(project.id)
        materials = (
            list(source_material_ids)
            if source_material_ids is not None
            else list(previous.source_material_ids if previous else [])
        )
        revision = AdvertisingRevision(
            tenant_id=self.context.tenant_id,
            project_id=project.id,
            revision_index=index,
            plan=plan.model_dump(),
            plan_source=plan_source,
            source_material_ids=materials,
            image_size=previous.image_size if previous else "1280*1280",
            image_ratio=previous.image_ratio if previous else "1:1",
            image_n=previous.image_n if previous else 1,
            prompt_extend=previous.prompt_extend if previous else True,
            watermark=previous.watermark if previous else False,
            llm_model=str(usage.get("model_name") or (previous.llm_model if previous else "") or ""),
            llm_usage=usage or (previous.llm_usage if previous else {}),
            warnings=plan.warnings,
        )
        self.session.add(revision)
        await self.session.flush()
        return revision

    async def _sync_image_status(self, project: AdvertisingProject) -> None:
        revision = await self._current_revision(project)
        if revision is None or not revision.creative_task_id:
            return
        try:
            task = await self.creative.get(revision.creative_task_id)
        except AppError:
            return
        mapping = {
            CreativeTaskStatus.SUCCEEDED: AdvertisingStatus.COMPLETED,
            CreativeTaskStatus.PARTIAL_SUCCESS: AdvertisingStatus.PARTIAL_SUCCESS,
            CreativeTaskStatus.FAILED: AdvertisingStatus.FAILED,
            CreativeTaskStatus.CANCELLED: AdvertisingStatus.FAILED,
            CreativeTaskStatus.SUBMISSION_UNKNOWN: AdvertisingStatus.IMAGE_GENERATING,
        }
        next_status = mapping.get(task.status)
        if next_status and project.status != next_status:
            project.status = next_status
            if task.status in {CreativeTaskStatus.FAILED, CreativeTaskStatus.CANCELLED}:
                project.error_code = task.error_code
                project.error_message = task.error_message
            elif task.status == CreativeTaskStatus.SUCCEEDED:
                project.error_code = None
                project.error_message = None
            await self.session.commit()

    async def _to_out(self, project: AdvertisingProject, *, include_revisions: bool) -> AdvertisingProjectOut:
        revisions = await self.repo.revisions_for(project.id) if include_revisions else []
        if not include_revisions and project.current_revision_id:
            current = await self.repo.get_revision(project.current_revision_id)
            revisions = [current] if current else []
        outs: list[AdvertisingRevisionOut] = []
        for row in revisions:
            task: CreativeTaskOut | None = None
            if include_revisions and row.creative_task_id:
                try:
                    task = await self.creative.get(row.creative_task_id)
                except AppError:
                    task = None
            outs.append(_revision_out(row, task))
        current_out = next((item for item in outs if item.id == project.current_revision_id), outs[0] if outs else None)
        return AdvertisingProjectOut(
            id=project.id,
            name=project.name,
            source_type=project.source_type,
            erp_product_id=project.erp_product_id,
            erp_sku_id=project.erp_sku_id,
            product_snapshot=_public_snapshot(project.product_snapshot or {}),
            platform=project.platform,
            market=project.market,
            language=project.language,
            style=project.style,
            form=project.form,
            extra_requirements=project.extra_requirements,
            parameters=project.parameters or {},
            status=project.status,
            current_revision_id=project.current_revision_id,
            error_code=project.error_code,
            error_message=project.error_message,
            trace_id=project.trace_id,
            created_at=project.created_at,
            updated_at=project.updated_at,
            current_revision=current_out,
            revisions=outs if include_revisions else [],
        )

    def _access_token(self) -> str:
        if self._access_token_override:
            return self._access_token_override
        token = ""
        if self.request is not None:
            token = str(getattr(self.request.state, "access_token", "") or "")
        if not token:
            raise AppError("未登录", code=40100, status_code=401)
        return token

    def _require_product_read(self) -> None:
        if "product:read" not in self.context.permission_codes:
            raise AppError("缺少商品读取权限", code=40320, status_code=403)


def _choice(value: str | None, allowed: tuple[str, ...], default: str) -> str:
    cleaned = (value or default).strip().upper() if default.isupper() else (value or default).strip()
    if default.islower():
        cleaned = (value or default).strip().lower()
    mapping = {item.upper(): item for item in allowed}
    return mapping.get(cleaned.upper(), default)


def _image_geometry(ratio: str | None, size: str | None, material_ids: list[Any] | None) -> tuple[str, str]:
    ids = [item for item in (material_ids or []) if item]
    if ids:
        formatted = (size or "1K").strip().upper()
        return "1:1", formatted if formatted in {"1K", "2K"} else "1K"
    chosen_ratio = (ratio or "1:1").strip()
    if chosen_ratio in _RATIO_SIZE:
        return chosen_ratio, _RATIO_SIZE[chosen_ratio]
    if size and "*" in size:
        for label, preset in _RATIO_SIZE.items():
            if preset == size:
                return label, size
        return "1:1", size
    return "1:1", "1280*1280"


def _pick_sku(detail: dict[str, Any], sku_id: int | None) -> dict[str, Any] | None:
    skus = detail.get("skus") if isinstance(detail.get("skus"), list) else []
    typed = [item for item in skus if isinstance(item, dict)]
    if sku_id:
        for item in typed:
            if int(item.get("id") or 0) == int(sku_id):
                return {
                    "id": item.get("id"),
                    "sku_code": item.get("sku_code"),
                    "name": item.get("name"),
                    "spec_values": item.get("spec_values") or {},
                }
        raise AppError("所选 SKU 不属于该商品", code=40084, status_code=400)
    if not typed:
        return None
    item = typed[0]
    return {
        "id": item.get("id"),
        "sku_code": item.get("sku_code"),
        "name": item.get("name"),
        "spec_values": item.get("spec_values") or {},
    }


def _apply_patch(plan: AdvertisingPlan, payload: AdvertisingPlanPatch) -> None:
    if payload.headline is not None:
        plan.headline = payload.headline.strip()
    if payload.primary_text is not None:
        plan.primary_text = payload.primary_text.strip()
    if payload.description is not None:
        plan.description = payload.description.strip()
    if payload.cta is not None:
        plan.cta = payload.cta.strip()
    if payload.selling_points is not None:
        plan.selling_points = [item.strip() for item in payload.selling_points if item.strip()][:6]
    if payload.keywords is not None:
        plan.keywords = [item.strip() for item in payload.keywords if item.strip()][:12]
    if payload.image_prompt is not None:
        plan.image_prompt = payload.image_prompt.strip()
    if payload.negative_prompt is not None:
        plan.negative_prompt = payload.negative_prompt.strip()


def _advertising_span(name: str, project: AdvertisingProject, extra: dict[str, Any] | None = None):
    try:
        from neorvion_observability import business_attributes, start_span
    except Exception:
        return nullcontext()
    payload = {
        "advertising.project_id": project.id,
        "advertising.source_type": project.source_type,
        "advertising.revision_id": project.current_revision_id,
        "advertising.platform": project.platform,
        **(extra or {}),
    }
    return start_span(
        name,
        attributes=business_attributes(
            request_id=get_request_id(),
            tenant_id=project.tenant_id,
            request_type="ADVERTISING",
            execution_source="ADVERTISING_PAGE",
            extra=payload,
        ),
    )


_SECRET_SNAPSHOT_KEYS = frozenset({"token", "access_token", "api_key", "secret", "authorization", "password"})


def _public_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for key, value in snapshot.items():
        lowered = key.lower()
        if lowered in _SECRET_SNAPSHOT_KEYS or "token" in lowered or lowered.endswith("_key"):
            continue
        cleaned[key] = value
    return cleaned


def _revision_out(row: AdvertisingRevision, task: CreativeTaskOut | None) -> AdvertisingRevisionOut:
    plan = AdvertisingPlan.model_validate(row.plan or {})
    materials = [int(item) for item in (row.source_material_ids or []) if str(item).isdigit() or isinstance(item, int)]
    return AdvertisingRevisionOut(
        id=row.id,
        project_id=row.project_id,
        revision_index=row.revision_index,
        plan=plan,
        plan_source=row.plan_source,
        source_material_ids=materials,
        image_size=row.image_size,
        image_ratio=row.image_ratio,
        image_n=row.image_n,
        prompt_extend=row.prompt_extend,
        watermark=row.watermark,
        creative_task_id=row.creative_task_id,
        llm_model=row.llm_model,
        llm_usage=row.llm_usage or {},
        warnings=[str(item) for item in (row.warnings or [])],
        confirmed_at=row.confirmed_at,
        created_at=row.created_at,
        creative_task=task,
    )
