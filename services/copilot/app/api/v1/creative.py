from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Query

from app.api.deps import (
    CreativeEditContext,
    CreativeGenerateContext,
    CreativeMutateContext,
    CreativeReadContext,
    DbSession,
)
from app.schemas.common import ApiResponse, ok
from app.schemas.creative import (
    CreativeCapabilitiesOut,
    CreativeEditIn,
    CreativeGenerateIn,
    CreativeLineageOut,
    CreativeListOut,
    CreativeTaskOut,
)
from app.services.creative import CreativeService

router = APIRouter(prefix="/creative", tags=["creative"])


def _service(db: DbSession, context) -> CreativeService:
    return CreativeService(db, context)  # type: ignore[arg-type]


@router.get("/models", response_model=ApiResponse[CreativeCapabilitiesOut])
async def creative_models(context: CreativeReadContext, db: DbSession):
    return ok(await _service(db, context).capabilities())


@router.post("/generations", response_model=ApiResponse[CreativeTaskOut])
async def create_generation(payload: CreativeGenerateIn, context: CreativeGenerateContext, db: DbSession):
    return ok(await _service(db, context).create(payload), "任务已创建")


@router.get("/generations", response_model=ApiResponse[CreativeListOut])
async def list_generations(
    context: CreativeReadContext,
    db: DbSession,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=50),
    status: str | None = None,
    model: str | None = None,
    task_type: str | None = None,
    q: str | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    recent: bool = False,
):
    return ok(
        await _service(db, context).list_tasks(
            page=page,
            page_size=page_size,
            status=status,
            model=model,
            task_type=task_type,
            keyword=q,
            created_from=created_from,
            created_to=created_to,
            recent=recent,
        )
    )


@router.get("/generations/{task_id}", response_model=ApiResponse[CreativeTaskOut])
async def get_generation(task_id: int, context: CreativeReadContext, db: DbSession):
    return ok(await _service(db, context).get(task_id))


@router.post("/generations/{task_id}/retry", response_model=ApiResponse[CreativeTaskOut])
async def retry_generation(task_id: int, context: CreativeMutateContext, db: DbSession):
    return ok(await _service(db, context).retry(task_id), "已按原参数重新排队")


@router.post("/generations/{task_id}/cancel", response_model=ApiResponse[CreativeTaskOut])
async def cancel_generation(task_id: int, context: CreativeMutateContext, db: DbSession):
    return ok(await _service(db, context).cancel(task_id), "已取消")


@router.delete("/generations/{task_id}", response_model=ApiResponse[None])
async def archive_generation(task_id: int, context: CreativeMutateContext, db: DbSession):
    await _service(db, context).archive(task_id)
    return ok(None, "已从历史中移除，素材仍保留")


@router.post("/edits", response_model=ApiResponse[CreativeTaskOut])
async def create_edit(payload: CreativeEditIn, context: CreativeEditContext, db: DbSession):
    return ok(await _service(db, context).create_edit(payload), "编辑任务已创建")


@router.get("/lineage/{material_id}", response_model=ApiResponse[CreativeLineageOut])
async def material_lineage(material_id: int, context: CreativeReadContext, db: DbSession):
    return ok(await _service(db, context).lineage(material_id))
