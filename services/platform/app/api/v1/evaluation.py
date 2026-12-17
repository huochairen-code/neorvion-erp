from datetime import datetime
from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import AdminPrincipal, DbSession, Principal, TenantScopeDep
from app.models.evaluation import EvalCaseResult, EvalJob, EvalTarget
from app.schemas.common import ApiResponse, PageOut, ok
from app.services.evaluation import EvaluationHubService
from app.tasks import worker

router = APIRouter(prefix="/eval")


class EvalTargetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_service: str
    tenant_id: int
    target_type: str
    source_dataset_id: int
    source_experiment_id: int | None
    display_name: str
    status: str
    current_version: int | None
    last_synced_at: datetime | None


class EvalJobCreate(BaseModel):
    target_id: int
    execution_kind: str = "REPLAY"
    source_dataset_version_id: int | None = None
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=96)


class EvalJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    target_id: int
    tenant_id: int
    source_service: str
    source_dataset_id: int
    source_experiment_id: int | None
    source_run_id: int | None
    execution_kind: str
    status: str
    summary_metrics: dict[str, Any]
    error_message: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class EvalCaseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    job_id: int
    source_case_id: str
    status: str
    expected: dict[str, Any]
    actual: dict[str, Any]
    metrics: dict[str, Any]
    failure_reason: str | None
    judge_type: str


@router.get("/overview")
async def eval_overview(
    principal: Principal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict[str, Any]]:
    service = EvaluationHubService(db)
    targets = await service.list_targets(scope.ids)
    jobs, total = await service.list_jobs(scope.ids, 1, 20)
    return ok(
        {
            "target_count": len(targets),
            "job_count": total,
            "recent_jobs": [EvalJobOut.model_validate(row).model_dump(mode="json") for row in jobs],
        }
    )


@router.post("/targets/sync")
async def sync_targets(
    principal: AdminPrincipal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict[str, int]]:
    count = await EvaluationHubService(db).sync_targets(scope.ids)
    return ok({"synced": count}, "已同步评测对象")


@router.get("/targets")
async def list_targets(
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
    target_type: str | None = None,
) -> ApiResponse[list[EvalTargetOut]]:
    rows = await EvaluationHubService(db).list_targets(scope.ids, target_type)
    return ok([EvalTargetOut.model_validate(row) for row in rows])


@router.post("/jobs")
async def create_job(
    payload: EvalJobCreate,
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[EvalJobOut]:
    job = await EvaluationHubService(db).create_job(
        principal,
        target_id=payload.target_id,
        tenant_ids=scope.ids,
        execution_kind=payload.execution_kind,
        source_dataset_version_id=payload.source_dataset_version_id,
        idempotency_key=payload.idempotency_key,
    )
    await worker.schedule_eval(job.id)
    return ok(EvalJobOut.model_validate(job), "已创建评测任务")


@router.get("/jobs")
async def list_jobs(
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> ApiResponse[PageOut[EvalJobOut]]:
    rows, total = await EvaluationHubService(db).list_jobs(scope.ids, page, page_size)
    return ok(
        PageOut(
            items=[EvalJobOut.model_validate(row) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
        )
    )


@router.get("/jobs/{job_id}")
async def job_detail(
    job_id: int, principal: Principal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict[str, Any]]:
    service = EvaluationHubService(db)
    job = await service.get_job(job_id, scope.ids)
    if job.source_run_id:
        try:
            job = await service.collect_job(job_id)
        except Exception:
            job = await service.get_job(job_id, scope.ids)
    cases = await service.list_case_results(job.id, scope.ids)
    return ok(
        {
            "job": EvalJobOut.model_validate(job).model_dump(mode="json"),
            "cases": [EvalCaseOut.model_validate(row).model_dump(mode="json") for row in cases],
            "failed_cases": [
                EvalCaseOut.model_validate(row).model_dump(mode="json")
                for row in cases
                if row.status == "FAILED"
            ],
        }
    )
