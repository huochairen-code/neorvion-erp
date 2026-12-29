from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Query, Request
from fastapi.responses import Response

from app.api.deps import (
    AdvertisingCreateContext,
    AdvertisingReadContext,
    AdvertisingUpdateContext,
    DbSession,
)
from app.schemas.advertising import (
    AdvertisingListOut,
    AdvertisingOptionsOut,
    AdvertisingPlanPatch,
    AdvertisingPlanRequest,
    AdvertisingProjectIn,
    AdvertisingProjectOut,
)
from app.schemas.common import ApiResponse, ok
from app.services.advertising import AdvertisingService

router = APIRouter(prefix="/advertising", tags=["advertising"])


def _service(db: DbSession, context, request: Request | None = None) -> AdvertisingService:
    return AdvertisingService(db, context, request=request)


@router.get("/options", response_model=ApiResponse[AdvertisingOptionsOut])
async def advertising_options(context: AdvertisingReadContext, db: DbSession):
    return ok(await _service(db, context).options())


@router.get("/products")
async def search_products(
    request: Request,
    context: AdvertisingReadContext,
    db: DbSession,
    q: str | None = Query(default=None, max_length=64),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=50),
):
    return ok(await _service(db, context, request).search_products(q=q, page=page, page_size=page_size))


@router.get("/products/{product_id}")
async def get_product(product_id: int, request: Request, context: AdvertisingReadContext, db: DbSession):
    return ok(await _service(db, context, request).get_product(product_id))


@router.post("/projects", response_model=ApiResponse[AdvertisingProjectOut])
async def create_project(
    payload: AdvertisingProjectIn, request: Request, context: AdvertisingCreateContext, db: DbSession
):
    return ok(await _service(db, context, request).create(payload), "广告作品已创建")


@router.get("/projects", response_model=ApiResponse[AdvertisingListOut])
async def list_projects(
    context: AdvertisingReadContext,
    db: DbSession,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=50),
):
    return ok(await _service(db, context).list_projects(page=page, page_size=page_size))


@router.get("/projects/{project_id}", response_model=ApiResponse[AdvertisingProjectOut])
async def get_project(project_id: int, context: AdvertisingReadContext, db: DbSession):
    return ok(await _service(db, context).get(project_id))


@router.post("/projects/{project_id}/plan", response_model=ApiResponse[AdvertisingProjectOut])
async def generate_plan(
    project_id: int,
    request: Request,
    context: AdvertisingCreateContext,
    db: DbSession,
    payload: AdvertisingPlanRequest | None = None,
):
    return ok(
        await _service(db, context, request).generate_plan(
            project_id,
            refresh_product=bool(payload.refresh_product) if payload else False,
            source_material_ids=payload.source_material_ids if payload else None,
        ),
        "广告方案已生成",
    )


@router.patch("/projects/{project_id}/plan", response_model=ApiResponse[AdvertisingProjectOut])
async def patch_plan(
    project_id: int, payload: AdvertisingPlanPatch, context: AdvertisingUpdateContext, db: DbSession
):
    return ok(await _service(db, context).patch_plan(project_id, payload), "广告方案已更新")


@router.post("/projects/{project_id}/confirm", response_model=ApiResponse[AdvertisingProjectOut])
async def confirm_images(project_id: int, context: AdvertisingCreateContext, db: DbSession):
    return ok(await _service(db, context).confirm_images(project_id), "已提交图片生成")


@router.post("/projects/{project_id}/retry-image", response_model=ApiResponse[AdvertisingProjectOut])
async def retry_images(project_id: int, context: AdvertisingCreateContext, db: DbSession):
    return ok(await _service(db, context).retry_images(project_id), "已重试图片生成")


@router.post("/projects/{project_id}/export")
async def export_project(project_id: int, context: AdvertisingReadContext, db: DbSession):
    filename, data = await _service(db, context).export_zip(project_id)
    headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"}
    return Response(content=data, media_type="application/zip", headers=headers)
