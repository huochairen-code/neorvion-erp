from __future__ import annotations

import logging
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.request_id import get_request_id
from app.core.tenant import TenantContext
from app.images.download import download_generated_image
from app.images.factory import get_image_provider
from app.images.provider import ImageProvider
from app.images.sizes import generation_capabilities, validate_generation_params
from app.images.types import (
    GenerationSubmit,
    ImageCandidate,
    ImageProviderError,
    ProviderTaskStatus,
    SubmissionOutcome,
)
from app.models.creative import (
    ACTIVE_STATUSES,
    TERMINAL_STATUSES,
    CreativeEntryPoint,
    CreativeTask,
    CreativeTaskResult,
    CreativeTaskStatus,
    CreativeTaskType,
)
from app.models.material import Material, MaterialSourceType
from app.repositories.creative import CreativeRepository, lease_deadline
from app.schemas.creative import (
    CreativeCapabilitiesOut,
    CreativeGenerateIn,
    CreativeListOut,
    CreativeResultOut,
    CreativeTaskOut,
)
from app.services.materials import MaterialService
from app.storage.base import StorageProvider
from app.tasks.creative_queue import enqueue_creative_task, hit_generate_rate_limit

logger = logging.getLogger(__name__)
_CLIENT_ID_RE = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


class CreativeService:
    """统一生图业务。页面、历史重试和未来 Agent Tool 都应调用这里，而不是直连 DashScope。"""

    def __init__(
        self,
        session: AsyncSession,
        context: TenantContext,
        *,
        provider: ImageProvider | None = None,
        storage: StorageProvider | None = None,
    ) -> None:
        self.session = session
        self.context = context
        self.repo = CreativeRepository(session, context.tenant_id)
        self.provider = provider or get_image_provider()
        self.storage = storage

    async def capabilities(self) -> CreativeCapabilitiesOut:
        raw = generation_capabilities(settings.image_generation_model)
        return CreativeCapabilitiesOut(
            provider=str(raw["provider"]),
            model=str(raw["model"]),
            api_key_configured=bool(settings.resolved_image_api_key()),
            sizes=list(raw["sizes"]),  # type: ignore[arg-type]
            n_min=int(raw["n_min"]),
            n_max=int(raw["n_max"]),
            prompt_max=int(raw["prompt_max"]),
            negative_prompt_max=int(raw["negative_prompt_max"]),
            prompt_extend_default=bool(raw["prompt_extend_default"]),
            watermark_default=bool(raw["watermark_default"]),
            note=str(raw["note"]),
        )

    async def create(self, payload: CreativeGenerateIn) -> CreativeTaskOut:
        if not _CLIENT_ID_RE.fullmatch(payload.client_request_id.strip()):
            raise AppError("client_request_id 格式无效", code=40077, status_code=400)
        prompt, negative, size, count = validate_generation_params(
            prompt=payload.prompt,
            negative_prompt=payload.negative_prompt,
            size=payload.size,
            n=min(payload.n, settings.creative_max_n),
            seed=payload.seed,
        )
        existing = await self.repo.get_by_client_request(payload.client_request_id.strip())
        if existing is not None:
            return await self._to_out(existing)
        if not settings.resolved_image_api_key():
            raise AppError("未配置图像模型密钥，无法生图", code=40083, status_code=400)
        if await hit_generate_rate_limit(self.context.tenant_id, self.context.user_id):
            raise AppError("生成过于频繁，请稍后再试", code=42970, status_code=429)
        since = datetime.now(UTC) - timedelta(seconds=60)
        if await self.repo.count_user_since(self.context.user_id, since) >= settings.creative_user_rpm:
            raise AppError("生成过于频繁，请稍后再试", code=42970, status_code=429)
        if await self.repo.count_active() >= settings.creative_tenant_concurrency:
            raise AppError("当前租户生图任务过多，请等待进行中的任务完成", code=42971, status_code=429)
        now = datetime.now(UTC)
        row = CreativeTask(
            tenant_id=self.context.tenant_id,
            created_by=self.context.user_id,
            task_type=CreativeTaskType.IMAGE_GENERATION,
            entry_point=payload.entry_point
            if payload.entry_point in {item.value for item in CreativeEntryPoint}
            else CreativeEntryPoint.IMAGE_PAGE,
            provider=settings.image_provider.strip().lower() or "dashscope",
            model=settings.image_generation_model,
            prompt=prompt,
            negative_prompt=negative,
            parameters={
                "size": size,
                "n": count,
                "prompt_extend": payload.prompt_extend,
                "watermark": payload.watermark,
                "seed": payload.seed,
                "ratio": payload.ratio,
            },
            status=CreativeTaskStatus.PENDING,
            client_request_id=payload.client_request_id.strip(),
            trace_id=get_request_id(),
            poll_after=now,
        )
        self.session.add(row)
        try:
            await self.session.flush()
            self.repo.add_event(row.id, "CREATED", {"n": count, "size": size, "model": row.model})
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            duplicated = await self.repo.get_by_client_request(payload.client_request_id.strip())
            if duplicated is None:
                raise
            return await self._to_out(duplicated)
        await self.session.refresh(row)
        queued = await enqueue_creative_task(self.context.tenant_id, row.id)
        logger.info(
            "creative task created id=%s queued=%s n=%s",
            row.id,
            queued,
            count,
        )
        return await self._to_out(row)

    async def retry(self, task_id: int) -> CreativeTaskOut:
        source = await self._require(task_id)
        payload = CreativeGenerateIn(
            prompt=source.prompt,
            negative_prompt=source.negative_prompt,
            size=str(source.parameters.get("size") or "1280*1280"),
            ratio=source.parameters.get("ratio"),
            n=int(source.parameters.get("n") or 1),
            prompt_extend=bool(source.parameters.get("prompt_extend", True)),
            watermark=bool(source.parameters.get("watermark", False)),
            seed=source.parameters.get("seed"),
            client_request_id=f"retry-{uuid4().hex}",
            entry_point=CreativeEntryPoint.HISTORY_RETRY,
        )
        return await self.create(payload)

    async def get(self, task_id: int) -> CreativeTaskOut:
        return await self._to_out(await self._require(task_id))

    async def list_tasks(
        self,
        *,
        page: int = 1,
        page_size: int = 20,
        status: str | None = None,
        model: str | None = None,
        keyword: str | None = None,
        created_from: datetime | None = None,
        created_to: datetime | None = None,
        recent: bool = False,
    ) -> CreativeListOut:
        page = max(1, page)
        page_size = min(50, max(1, page_size))
        if recent:
            rows = await self.repo.recent(limit=page_size)
            total = len(rows)
        else:
            rows, total = await self.repo.list_tasks(
                page=page,
                page_size=page_size,
                status=status,
                model=model,
                keyword=keyword,
                created_from=created_from,
                created_to=created_to,
            )
        items = await self._to_outs(rows)
        return CreativeListOut(items=items, total=total, page=page, page_size=page_size)

    async def cancel(self, task_id: int) -> CreativeTaskOut:
        row = await self.repo.lock(task_id)
        if row is None:
            raise AppError("创作任务不存在", code=40480, status_code=404)
        if row.status not in {CreativeTaskStatus.PENDING, CreativeTaskStatus.SUBMISSION_UNKNOWN}:
            raise AppError("进行中的生图任务不能取消，以免无法确认计费", code=40970, status_code=409)
        row.status = CreativeTaskStatus.CANCELLED
        row.finished_at = datetime.now(UTC)
        row.lease_owner = None
        row.lease_until = None
        self.repo.add_event(row.id, "CANCELLED", {})
        await self.session.commit()
        await self.session.refresh(row)
        return await self._to_out(row)

    async def archive(self, task_id: int) -> None:
        row = await self._require(task_id)
        row.archived_at = datetime.now(UTC)
        self.repo.add_event(row.id, "ARCHIVED", {"keep_materials": True})
        await self.session.commit()

    async def _require(self, task_id: int) -> CreativeTask:
        row = await self.repo.get(task_id)
        if row is None:
            raise AppError("创作任务不存在", code=40480, status_code=404)
        return row

    async def _to_out(self, row: CreativeTask) -> CreativeTaskOut:
        return (await self._to_outs([row]))[0]

    async def _to_outs(self, rows: list[CreativeTask]) -> list[CreativeTaskOut]:
        grouped = await self.repo.results_for([row.id for row in rows])
        items: list[CreativeTaskOut] = []
        for row in rows:
            results: list[CreativeResultOut] = []
            for result, material in grouped.get(row.id, []):
                results.append(
                    CreativeResultOut(
                        output_index=result.output_index,
                        material_id=result.material_id,
                        name=material.name if material else None,
                        mime_type=material.mime_type if material else None,
                        width=material.width if material else None,
                        height=material.height if material else None,
                        file_available=None if material is None else True,
                    )
                )
            items.append(
                CreativeTaskOut(
                    id=row.id,
                    task_type=row.task_type,
                    entry_point=row.entry_point,
                    provider=row.provider,
                    model=row.model,
                    prompt=row.prompt,
                    negative_prompt=row.negative_prompt,
                    parameters=_public_parameters(row.parameters or {}),
                    status=row.status,
                    client_request_id=row.client_request_id,
                    trace_id=row.trace_id,
                    provider_request_id=row.provider_request_id,
                    error_code=row.error_code,
                    error_message=row.error_message,
                    usage=row.usage or {},
                    duration_ms=row.duration_ms,
                    created_at=row.created_at,
                    started_at=row.started_at,
                    finished_at=row.finished_at,
                    results=results,
                    expected_count=int((row.parameters or {}).get("n") or 1),
                )
            )
        return items


class CreativeRunner:
    """单步推进生图任务。网络请求不包在数据库事务里。"""

    def __init__(
        self,
        session: AsyncSession,
        context: TenantContext,
        owner: str,
        *,
        provider: ImageProvider | None = None,
        storage: StorageProvider | None = None,
    ) -> None:
        self.session = session
        self.context = context
        self.owner = owner
        self.repo = CreativeRepository(session, context.tenant_id)
        self.provider = provider or get_image_provider()
        self.storage = storage

    async def tick(self, task_id: int) -> bool:
        row = await self.repo.lock(task_id)
        if row is None:
            return False
        now = datetime.now(UTC)
        if row.status in TERMINAL_STATUSES:
            return False
        if row.lease_until and row.lease_until > now and row.lease_owner not in {None, self.owner}:
            return True
        if row.poll_after and row.poll_after > now and row.lease_owner not in {None, self.owner}:
            return True
        row.lease_owner = self.owner
        row.lease_until = lease_deadline(settings.creative_lease_seconds)
        if row.started_at is None:
            row.started_at = now
        await self.session.commit()
        await self.session.refresh(row)

        if self._timed_out(row, now):
            await self._fail(row, "Timeout", "生图任务超时")
            return False
        if row.status == CreativeTaskStatus.SUBMISSION_UNKNOWN:
            # 不能确认供应商是否已计费，禁止自动重提；等待人工取消或后续对账。
            return False
        if row.status in {CreativeTaskStatus.PENDING, CreativeTaskStatus.SUBMITTING} and not row.provider_task_id:
            return await self._submit(row)
        if row.status == CreativeTaskStatus.SUBMITTING and row.provider_task_id:
            row.status = CreativeTaskStatus.RUNNING
            await self.session.commit()
        if row.status in {CreativeTaskStatus.RUNNING, CreativeTaskStatus.SUBMITTING}:
            return await self._poll(row)
        if row.status == CreativeTaskStatus.IMPORTING:
            return await self._import(row)
        return False

    def _timed_out(self, row: CreativeTask, now: datetime) -> bool:
        started = row.started_at or row.created_at
        if started.tzinfo is None:
            started = started.replace(tzinfo=UTC)
        return (now - started).total_seconds() > settings.creative_timeout_seconds

    async def _submit(self, row: CreativeTask) -> bool:
        row.status = CreativeTaskStatus.SUBMITTING
        await self.session.commit()
        request = GenerationSubmit(
            model=row.model,
            prompt=row.prompt,
            negative_prompt=row.negative_prompt,
            size=str(row.parameters.get("size") or "1280*1280"),
            n=int(row.parameters.get("n") or 1),
            prompt_extend=bool(row.parameters.get("prompt_extend", True)),
            watermark=bool(row.parameters.get("watermark", False)),
            seed=row.parameters.get("seed"),
        )
        try:
            result = await self.provider.submit_generation(request)
        except ImageProviderError as exc:
            await self.session.refresh(row)
            if exc.unknown_submission:
                row.status = CreativeTaskStatus.SUBMISSION_UNKNOWN
                row.error_code = exc.code
                row.error_message = exc.message[:500]
                row.provider_request_id = exc.request_id or row.provider_request_id
                self.repo.add_event(row.id, "SUBMISSION_UNKNOWN", {"code": exc.code})
                await self.session.commit()
                return False
            if exc.retryable:
                row.status = CreativeTaskStatus.PENDING
                row.poll_after = datetime.now(UTC) + timedelta(seconds=settings.creative_poll_seconds)
                row.error_code = exc.code
                row.error_message = exc.message[:500]
                await self.session.commit()
                return True
            await self._fail(row, exc.code, exc.message)
            return False

        await self.session.refresh(row)
        row.provider_request_id = result.request_id or row.provider_request_id
        if result.outcome == SubmissionOutcome.ACCEPTED and result.provider_task_id:
            row.provider_task_id = result.provider_task_id
            row.status = CreativeTaskStatus.RUNNING
            row.poll_after = datetime.now(UTC) + timedelta(seconds=settings.creative_poll_seconds)
            row.error_code = None
            row.error_message = None
            self.repo.add_event(row.id, "SUBMITTED", {"provider_task_id": result.provider_task_id})
            await self.session.commit()
            return True
        if result.outcome == SubmissionOutcome.UNKNOWN:
            row.status = CreativeTaskStatus.SUBMISSION_UNKNOWN
            row.error_code = result.error_code
            row.error_message = (result.error_message or "提交结果不确定")[:500]
            self.repo.add_event(row.id, "SUBMISSION_UNKNOWN", {"code": result.error_code})
            await self.session.commit()
            return False
        await self._fail(row, result.error_code or "Rejected", result.error_message or "供应商拒绝生图")
        return False

    async def _poll(self, row: CreativeTask) -> bool:
        if not row.provider_task_id:
            await self._fail(row, "MissingProviderTask", "缺少供应商任务 ID")
            return False
        try:
            view = await self.provider.get_task(row.provider_task_id)
        except ImageProviderError as exc:
            row.poll_attempts += 1
            row.poll_after = datetime.now(UTC) + timedelta(seconds=min(30, settings.creative_poll_seconds * 2))
            row.error_code = exc.code
            row.error_message = exc.message[:500]
            await self.session.commit()
            return row.poll_attempts < settings.creative_max_poll_attempts
        await self.session.refresh(row)
        row.poll_attempts += 1
        row.provider_request_id = view.request_id or row.provider_request_id
        if view.usage:
            row.usage = {**(row.usage or {}), **view.usage, "estimated": False}
        if view.status in {ProviderTaskStatus.PENDING, ProviderTaskStatus.RUNNING}:
            row.status = CreativeTaskStatus.RUNNING
            row.poll_after = datetime.now(UTC) + timedelta(seconds=settings.creative_poll_seconds)
            await self.session.commit()
            return True
        if view.status == ProviderTaskStatus.UNKNOWN:
            if row.poll_attempts >= settings.creative_max_poll_attempts:
                await self._fail(row, "Unknown", "供应商任务状态未知")
                return False
            row.poll_after = datetime.now(UTC) + timedelta(seconds=settings.creative_poll_seconds)
            await self.session.commit()
            return True
        if view.status in {ProviderTaskStatus.FAILED, ProviderTaskStatus.CANCELED}:
            await self._fail(
                row,
                view.error_code or view.status,
                view.error_message or "供应商任务失败",
            )
            return False
        row.status = CreativeTaskStatus.IMPORTING
        row.parameters = {**(row.parameters or {}), "_images": [_image_dict(item) for item in view.images]}
        self.repo.add_event(row.id, "PROVIDER_SUCCEEDED", {"count": len(view.images)})
        await self.session.commit()
        return await self._import(row)

    async def _import(self, row: CreativeTask) -> bool:
        images = [item for item in (row.parameters or {}).get("_images") or [] if isinstance(item, dict)]
        if not images:
            await self._fail(row, "EmptyResult", "供应商成功但未返回图片")
            return False
        imported = await self.repo.result_indexes(row.id)
        failures = 0
        for item in images:
            index = int(item.get("index") or 0)
            if index in imported:
                continue
            url = item.get("url")
            if not url:
                failures += 1
                self.repo.add_event(row.id, "IMPORT_SKIPPED", {"index": index, "reason": item.get("error_message")})
                continue
            try:
                payload = await self._download_with_retry(str(url))
                material = await MaterialService(self.session, self.context, storage=self.storage).ingest(
                    payload,
                    filename=f"ai-{row.id}-{index + 1}.png",
                    source_type=MaterialSourceType.AI_GENERATED,
                    name=_material_name(row.prompt, index),
                    tags=["AI生成"],
                )
            except Exception as exc:
                logger.warning("creative import failed task=%s index=%s err=%s", row.id, index, exc)
                failures += 1
                row.download_attempts += 1
                self.repo.add_event(
                    row.id,
                    "IMPORT_FAILED",
                    {"index": index, "error": str(exc)[:200]},
                )
                await self.session.commit()
                await self.session.refresh(row)
                continue
            await self.session.refresh(row)
            if index in await self.repo.result_indexes(row.id):
                continue
            self.session.add(
                CreativeTaskResult(
                    tenant_id=self.context.tenant_id,
                    task_id=row.id,
                    material_id=material.id,
                    output_index=index,
                )
            )
            try:
                await self.session.commit()
            except IntegrityError:
                await self.session.rollback()
            await self.session.refresh(row)
            imported.add(index)
        imported = await self.repo.result_indexes(row.id)
        if imported and failures:
            await self._finish(row, CreativeTaskStatus.PARTIAL_SUCCESS)
            return False
        if imported:
            await self._finish(row, CreativeTaskStatus.SUCCEEDED)
            return False
        await self._fail(row, "ImportFailed", "供应商已出图，但下载或入库全部失败，未重新计费生图")
        return False

    async def _download_with_retry(self, url: str) -> bytes:
        last: Exception | None = None
        for attempt in range(settings.creative_download_retries + 1):
            try:
                return await download_generated_image(
                    url,
                    max_bytes=settings.material_max_upload_bytes,
                    timeout=settings.creative_download_timeout_seconds,
                )
            except Exception as exc:
                last = exc
                if attempt >= settings.creative_download_retries:
                    break
        assert last is not None
        raise last

    async def _fail(self, row: CreativeTask, code: str, message: str) -> None:
        await self.session.refresh(row)
        row.status = CreativeTaskStatus.FAILED
        row.error_code = code[:80]
        row.error_message = message[:500]
        row.finished_at = datetime.now(UTC)
        row.lease_owner = None
        row.lease_until = None
        row.duration_ms = _duration(row)
        self.repo.add_event(row.id, "FAILED", {"code": code})
        await self.session.commit()

    async def _finish(self, row: CreativeTask, status: str) -> None:
        await self.session.refresh(row)
        row.status = status
        row.finished_at = datetime.now(UTC)
        row.lease_owner = None
        row.lease_until = None
        row.duration_ms = _duration(row)
        row.error_code = None if status == CreativeTaskStatus.SUCCEEDED else row.error_code
        self.repo.add_event(row.id, status, {"duration_ms": row.duration_ms})
        await self.session.commit()


def _duration(row: CreativeTask) -> int:
    end = row.finished_at or datetime.now(UTC)
    start = row.started_at or row.created_at
    if start.tzinfo is None:
        start = start.replace(tzinfo=UTC)
    if end.tzinfo is None:
        end = end.replace(tzinfo=UTC)
    return max(0, int((end - start).total_seconds() * 1000))


def _image_dict(item: ImageCandidate) -> dict[str, Any]:
    return {
        "index": item.index,
        "url": item.url,
        "actual_prompt": item.actual_prompt,
        "error_code": item.error_code,
        "error_message": item.error_message,
    }


def _public_parameters(parameters: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in parameters.items() if not str(key).startswith("_")}


def _material_name(prompt: str, index: int) -> str:
    stem = re.sub(r"\s+", " ", prompt).strip()[:40] or "AI 生成"
    return f"{stem}-{index + 1}"


def worker_context(tenant_id: int, user_id: int) -> TenantContext:
    return TenantContext(
        user_id=user_id,
        tenant_id=tenant_id,
        member_id=0,
        is_owner=False,
        role="SYSTEM",
        role_codes=("SYSTEM",),
        permission_codes=frozenset(
            {
                "copilot:use",
                "copilot:creative:generate",
                "copilot:material:upload",
                "copilot:material:read",
            }
        ),
        token_jti="creative-worker",
        token_version=0,
        authz_version=0,
    )
