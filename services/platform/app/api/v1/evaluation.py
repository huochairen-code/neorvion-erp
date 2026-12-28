from datetime import datetime
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import AdminPrincipal, DbSession, Principal, TenantScopeDep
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
    coverage_scope: str = "SOURCE"
    enable_judge: bool = False
    case_keys: list[str] | None = None
    replay_of_job_id: int | None = None
    token_budget: int | None = None
    cost_budget: float | None = None
    git_commit_sha: str | None = None
    image_digest: str | None = None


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
    config_snapshot: dict[str, Any] = {}
    dataset_content_hash: str | None = None
    gate_status: str = "PENDING"
    gate_detail: dict[str, Any] = {}
    source_dataset_version: int | None = None
    plan_id: int | None = None
    trigger_kind: str = "MANUAL"
    estimated_usage: dict[str, Any] = {}
    actual_usage: dict[str, Any] = {}
    coverage_scope: str = "SOURCE"
    result_class: str = "PENDING"
    engine_report: dict[str, Any] = {}
    evaluator_versions: dict[str, Any] = {}
    traffic_mark: str = ""
    replay_of_job_id: int | None = None
    git_commit_sha: str | None = None
    image_digest: str | None = None
    verification_class: str = "DETERMINISTIC"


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
    attribution_code: str | None = None
    attribution_source: str | None = None
    trace_id: str | None = None
    failure_class: str | None = None
    hard_failed: bool = False
    dimension_scores: dict[str, Any] = {}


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
        coverage_scope=payload.coverage_scope,
        enable_judge=payload.enable_judge,
        case_keys=payload.case_keys,
        replay_of_job_id=payload.replay_of_job_id,
        token_budget=payload.token_budget,
        cost_budget=payload.cost_budget,
        git_commit_sha=payload.git_commit_sha,
        image_digest=payload.image_digest,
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
    cases = await service.list_case_results(
        job.id, scope.ids, include_sensitive=principal.can_view_sensitive or principal.is_admin
    )
    from app.services.observability import ObservabilityService

    related, _ = await ObservabilityService(db).list_traces(
        scope.ids,
        source_service=job.source_service,
        request_type="EVAL",
        page=1,
        page_size=10,
    )
    return ok(
        {
            "job": EvalJobOut.model_validate(job).model_dump(mode="json"),
            "cases": cases,
            "failed_cases": [row for row in cases if row["status"] == "FAILED"],
            "related_traces": [
                {
                    "tenant_id": row.tenant_id,
                    "source_service": row.source_service,
                    "trace_id": row.trace_id,
                    "otel_trace_id": row.otel_trace_id,
                    "status": row.status,
                    "duration_ms": row.duration_ms,
                }
                for row in related
                if row.tenant_id == job.tenant_id
            ],
            "evaluators": await service.list_evaluator_results(job.id, scope.ids),
            "engine_report": job.engine_report,
            "result_class": job.result_class,
            "coverage_scope": job.coverage_scope,
            "trace_note": "评测 Trace 与线上 CHAT/RAG 分开。没有关联记录时不编造跳转。LIVE 表示真实运行，E2E 表示覆盖范围，二者不是互斥。",
        }
    )


@router.get("/jobs/{job_id}/cases/{case_id}")
async def case_detail(
    job_id: int,
    case_id: int,
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[dict[str, Any]]:
    detail = await EvaluationHubService(db).case_detail(
        job_id,
        case_id,
        scope.ids,
        include_sensitive=principal.can_view_sensitive or principal.is_admin,
    )
    return ok(detail)


@router.post("/jobs/{job_id}/rescore")
async def rescore_job(
    job_id: int,
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[EvalJobOut]:
    """只重新执行评估器，不重新调用被测 Agent / RAG。"""
    service = EvaluationHubService(db)
    source = await service.get_job(job_id, scope.ids)
    job = await service.create_job(
        principal,
        target_id=source.target_id,
        tenant_ids=scope.ids,
        execution_kind="REPLAY",
        source_dataset_version_id=source.source_dataset_version,
        replay_of_job_id=source.id,
        coverage_scope=source.coverage_scope or "SOURCE",
        idempotency_key=f"rescore-{source.id}-{principal.user_id}-{uuid4().hex[:8]}",
    )
    await worker.schedule_eval(job.id)
    return ok(EvalJobOut.model_validate(job), "已创建重评任务（不重新执行 Agent）")


class CompareIn(BaseModel):
    baseline_job_id: int
    candidate_job_id: int


class RegressionIn(BaseModel):
    job_id: int | None = None
    source_case_id: str | None = None
    trace_id: str | None = None
    target_id: int | None = None
    question: str
    failure_summary: str
    expected: dict[str, Any] | None = None
    expected_tools: list[str] | None = None
    failure_reason: str | None = None
    attribution_code: str | None = None


class RegressionConfirmIn(BaseModel):
    status: str
    expected: dict[str, Any] | None = None
    expected_tools: list[str] | None = None
    expected_origin: str | None = None
    promote: bool = False
    freeze: bool = False


@router.post("/compare")
async def compare_jobs(
    payload: CompareIn,
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[dict[str, Any]]:
    from app.services.eval_governance import EvalGovernanceService

    row = await EvalGovernanceService(db).compare(
        principal,
        scope.ids,
        baseline_job_id=payload.baseline_job_id,
        candidate_job_id=payload.candidate_job_id,
    )
    return ok(
        {
            "id": row.id,
            "baseline_job_id": row.baseline_job_id,
            "candidate_job_id": row.candidate_job_id,
            "comparable": row.comparable,
            "incompatibility_reason": row.incompatibility_reason,
            "matched_case_count": row.matched_case_count,
            "summary": row.summary,
            "case_diff": row.case_diff,
        }
    )


@router.get("/comparisons")
async def list_comparisons(
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> ApiResponse[PageOut[dict[str, Any]]]:
    from app.services.eval_governance import EvalGovernanceService

    rows, total = await EvalGovernanceService(db).list_comparisons(scope.ids, page, page_size)
    return ok(
        PageOut(
            items=[
                {
                    "id": row.id,
                    "baseline_job_id": row.baseline_job_id,
                    "candidate_job_id": row.candidate_job_id,
                    "comparable": row.comparable,
                    "incompatibility_reason": row.incompatibility_reason,
                    "summary": row.summary,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                }
                for row in rows
            ],
            total=total,
            page=page,
            page_size=page_size,
        )
    )


@router.post("/regression-cases")
async def create_regression(
    payload: RegressionIn,
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[dict[str, Any]]:
    from app.services.eval_governance import EvalGovernanceService

    row = await EvalGovernanceService(db).create_regression(
        principal,
        scope.ids,
        job_id=payload.job_id,
        source_case_id=payload.source_case_id,
        trace_id=payload.trace_id,
        target_id=payload.target_id,
        question=payload.question,
        failure_summary=payload.failure_summary,
        expected=payload.expected,
        expected_tools=payload.expected_tools,
        failure_reason=payload.failure_reason,
        attribution_code=payload.attribution_code,
    )
    return ok(
        {
            "id": row.id,
            "confirmation_status": row.confirmation_status,
            "source_service": row.source_service,
            "question": row.question,
        },
        "已创建回归候选，需人工确认后才能进入数据集",
    )


@router.get("/regression-cases")
async def list_regression(
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> ApiResponse[PageOut[dict[str, Any]]]:
    from app.services.eval_governance import EvalGovernanceService

    rows, total = await EvalGovernanceService(db).list_regression(scope.ids, page, page_size)
    return ok(
        PageOut(
            items=[
                {
                    "id": row.id,
                    "tenant_id": row.tenant_id,
                    "source_service": row.source_service,
                    "question": row.question,
                    "failure_summary": row.failure_summary,
                    "confirmation_status": row.confirmation_status,
                    "attribution_code": row.attribution_code,
                    "source_trace_id": row.source_trace_id,
                    "source_kind": row.source_kind,
                    "detection_basis": row.detection_basis,
                    "expected_origin": row.expected_origin,
                    "occurrence_count": row.occurrence_count,
                    "security_event_id": row.security_event_id,
                    "dataset_version_id": row.dataset_version_id,
                    "failure_class": getattr(row, "failure_class", None),
                    "fix_status": getattr(row, "fix_status", None),
                    "severity": getattr(row, "severity", None),
                    "is_critical": getattr(row, "is_critical", False),
                    "sample_id": getattr(row, "sample_id", None),
                    "experiment_id": getattr(row, "experiment_id", None),
                    "last_seen_at": row.last_seen_at.isoformat() if getattr(row, "last_seen_at", None) else None,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                }
                for row in rows
            ],
            total=total,
            page=page,
            page_size=page_size,
        )
    )


@router.post("/regression-cases/{case_id}/confirm")
async def confirm_regression(
    case_id: int,
    payload: RegressionConfirmIn,
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[dict[str, Any]]:
    from app.services.eval_governance import EvalGovernanceService

    row = await EvalGovernanceService(db).confirm_regression(
        principal,
        scope.ids,
        case_id,
        status=payload.status,
        expected=payload.expected,
        expected_tools=payload.expected_tools,
        expected_origin=payload.expected_origin,
        promote=payload.promote,
        freeze=payload.freeze,
    )
    return ok(
        {
            "id": row.id,
            "confirmation_status": row.confirmation_status,
            "dataset_version_id": row.dataset_version_id,
            "expected_origin": row.expected_origin,
            "promoted_at": row.promoted_at.isoformat() if row.promoted_at else None,
        },
        "已更新确认状态",
    )


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(
    job_id: int, principal: AdminPrincipal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[EvalJobOut]:
    job = await EvaluationHubService(db).cancel_job(principal, job_id, scope.ids)
    return ok(EvalJobOut.model_validate(job), "已取消")
