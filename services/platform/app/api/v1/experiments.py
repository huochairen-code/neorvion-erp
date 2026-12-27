from typing import Any

from app.api.deps import AdminPrincipal, DbSession, Principal, TenantScopeDep
from app.schemas.common import ApiResponse, PageOut, ok
from app.services.experiment_config import experiment_catalog as catalog_payload
from app.services.experiments import (
    ExperimentService,
    experiment_out,
    run_out,
    variant_out,
)
from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

router = APIRouter(prefix="/eval/experiments")


class VariantIn(BaseModel):
    role: str = "VARIANT"
    name: str = Field(min_length=1, max_length=128)
    model: dict[str, Any] = Field(default_factory=dict)
    prompt: dict[str, Any] = Field(default_factory=dict)
    rag: dict[str, Any] = Field(default_factory=dict)


class ExperimentCreateIn(BaseModel):
    target_id: int
    name: str = Field(min_length=1, max_length=128)
    purpose: str = ""
    hypothesis: str = ""
    execution_kind: str = "LIVE"
    coverage_scope: str = "SOURCE"
    enable_judge: bool = False
    source_dataset_version: int | None = None
    repeat_count: int = 1
    max_samples: int | None = None
    token_budget: int | None = None
    cost_budget: float | None = None
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=96)
    cloned_from_id: int | None = None
    variants: list[VariantIn]


class ExperimentUpdateIn(BaseModel):
    name: str | None = None
    purpose: str | None = None
    hypothesis: str | None = None
    execution_kind: str | None = None
    coverage_scope: str | None = None
    enable_judge: bool | None = None
    source_dataset_version: int | None = None
    repeat_count: int | None = None
    max_samples: int | None = None
    token_budget: int | None = None
    cost_budget: float | None = None
    variants: list[VariantIn] | None = None


class PromptVersionIn(BaseModel):
    tenant_id: int | None = None
    purpose: str
    name: str = Field(min_length=1, max_length=128)
    version: str = Field(min_length=1, max_length=32)
    content: str = Field(min_length=1)
    variables: list[str] = Field(default_factory=list)


@router.get("/catalog")
async def experiment_catalog(principal: Principal) -> ApiResponse[dict[str, Any]]:
    return ok(catalog_payload())


@router.get("")
async def list_experiments(
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: str | None = None,
) -> ApiResponse[PageOut[dict[str, Any]]]:
    service = ExperimentService(db)
    rows, total = await service.list_experiments(scope.ids, page, page_size, status)
    items = []
    for row in rows:
        runs = await service.list_runs(row.id)
        items.append(experiment_out(row, runs=runs))
    return ok(PageOut(items=items, total=total, page=page, page_size=page_size))


@router.post("")
async def create_experiment(
    payload: ExperimentCreateIn,
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[dict[str, Any]]:
    service = ExperimentService(db)
    row = await service.create_experiment(
        principal,
        scope.ids,
        payload.model_dump(),
    )
    variants = await service.list_variants(row.id)
    return ok(experiment_out(row, variants=variants), "已创建实验（未启动，配置可编辑）")


@router.get("/{experiment_id}")
async def get_experiment(
    experiment_id: int,
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[dict[str, Any]]:
    service = ExperimentService(db)
    row = await service.get_experiment(experiment_id, scope.ids)
    variants = await service.list_variants(row.id)
    runs = await service.list_runs(row.id)
    return ok(experiment_out(row, variants=variants, runs=runs))


@router.patch("/{experiment_id}")
async def update_experiment(
    experiment_id: int,
    payload: ExperimentUpdateIn,
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[dict[str, Any]]:
    service = ExperimentService(db)
    row = await service.update_experiment(
        principal,
        experiment_id,
        scope.ids,
        payload.model_dump(exclude_unset=True),
    )
    variants = await service.list_variants(row.id)
    return ok(experiment_out(row, variants=variants), "已更新实验")


@router.post("/{experiment_id}/start")
async def start_experiment(
    experiment_id: int,
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[dict[str, Any]]:
    service = ExperimentService(db)
    row = await service.start(principal, experiment_id, scope.ids)
    variants = await service.list_variants(row.id)
    runs = await service.list_runs(row.id)
    message = "已启动实验，配置已冻结"
    if row.combo_warning:
        message += "。组合变量实验结果无法直接证明某一项配置独立产生了改善"
    return ok(experiment_out(row, variants=variants, runs=runs), message)


@router.post("/{experiment_id}/cancel")
async def cancel_experiment(
    experiment_id: int,
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[dict[str, Any]]:
    service = ExperimentService(db)
    row = await service.cancel(principal, experiment_id, scope.ids)
    runs = await service.list_runs(row.id)
    return ok(experiment_out(row, runs=runs), "已取消实验")


@router.post("/{experiment_id}/clone")
async def clone_experiment(
    experiment_id: int,
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[dict[str, Any]]:
    service = ExperimentService(db)
    row = await service.clone(principal, experiment_id, scope.ids)
    variants = await service.list_variants(row.id)
    return ok(experiment_out(row, variants=variants), "已根据历史配置创建新实验")


@router.get("/{experiment_id}/compare")
async def compare_experiment(
    experiment_id: int,
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[dict[str, Any]]:
    return ok(await ExperimentService(db).compare(principal, experiment_id, scope.ids))


@router.get("/{experiment_id}/cases/{case_key}")
async def experiment_case(
    experiment_id: int,
    case_key: str,
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[dict[str, Any]]:
    return ok(await ExperimentService(db).case_diff(experiment_id, scope.ids, case_key))


@router.get("/{experiment_id}/variants")
async def list_variants(
    experiment_id: int,
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[list[dict[str, Any]]]:
    service = ExperimentService(db)
    await service.get_experiment(experiment_id, scope.ids)
    return ok([variant_out(item) for item in await service.list_variants(experiment_id)])


@router.get("/{experiment_id}/runs")
async def list_runs(
    experiment_id: int,
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[list[dict[str, Any]]]:
    service = ExperimentService(db)
    await service.get_experiment(experiment_id, scope.ids)
    return ok([run_out(item) for item in await service.list_runs(experiment_id)])


prompt_router = APIRouter(prefix="/eval/prompts")


@prompt_router.get("/versions")
async def list_prompt_versions(
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
    purpose: str | None = None,
) -> ApiResponse[list[dict[str, Any]]]:
    rows = await ExperimentService(db).list_prompt_versions(scope.ids, purpose)
    return ok(
        [
            {
                "id": row.id,
                "tenant_id": row.tenant_id,
                "purpose": row.purpose,
                "name": row.name,
                "version": row.version,
                "content": row.content,
                "variables": row.variables,
                "content_hash": row.content_hash,
                "created_at": row.created_at,
            }
            for row in rows
        ]
    )


@prompt_router.post("/versions")
async def create_prompt_version(
    payload: PromptVersionIn,
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[dict[str, Any]]:
    row = await ExperimentService(db).create_prompt_version(principal, scope.ids, payload.model_dump())
    return ok(
        {
            "id": row.id,
            "tenant_id": row.tenant_id,
            "purpose": row.purpose,
            "name": row.name,
            "version": row.version,
            "content_hash": row.content_hash,
            "created_at": row.created_at,
        },
        "已保存 Prompt 版本，不会自动发布到生产",
    )


@prompt_router.get("/diff")
async def prompt_diff(
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
    left_id: int = Query(...),
    right_id: int = Query(...),
) -> ApiResponse[dict[str, Any]]:
    return ok(await ExperimentService(db).prompt_diff(left_id, right_id, scope.ids))
