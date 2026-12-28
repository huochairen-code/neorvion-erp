"""持续评测计划、候选发现、质量门禁、发布评估与治理报告 API。"""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import AdminPrincipal, DbSession, Principal, TenantScopeDep
from app.schemas.common import ApiResponse, PageOut, ok
from app.services.candidates import CandidateDiscoveryService
from app.services.eval_plans import EvalPlanService
from app.services.optimization import OptimizationLoopService, regression_out
from app.services.release import ReleaseAssessmentService
from app.services.reports import GovernanceReportService
from app.tasks import worker

router = APIRouter()


class PlanCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    target_id: int
    dataset_version_id: int | None = None
    execution_kind: str = "REPLAY"
    trigger_kind: str = "MANUAL"
    interval_minutes: int = 1440
    timeout_seconds: int = 1800
    max_retries: int = 2
    max_concurrency: int = 1
    max_samples: int | None = None
    token_budget: int | None = None
    cost_budget: float | None = None
    min_interval_seconds: int = 300
    baseline_job_id: int | None = None
    gate_policy: dict[str, Any] = Field(default_factory=dict)
    eval_config: dict[str, Any] = Field(default_factory=dict)
    scoring: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True
    allow_live_candidate: bool = False
    trusted_live: bool = False


class PlanPatchIn(BaseModel):
    name: str | None = None
    dataset_version_id: int | None = None
    interval_minutes: int | None = None
    timeout_seconds: int | None = None
    max_retries: int | None = None
    max_concurrency: int | None = None
    max_samples: int | None = None
    token_budget: int | None = None
    cost_budget: float | None = None
    min_interval_seconds: int | None = None
    baseline_job_id: int | None = None
    gate_policy: dict[str, Any] | None = None
    eval_config: dict[str, Any] | None = None
    scoring: dict[str, Any] | None = None
    enabled: bool | None = None
    paused: bool | None = None


class PlanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    target_id: int
    tenant_id: int
    source_service: str
    dataset_version_id: int | None
    execution_kind: str
    trigger_kind: str
    interval_minutes: int
    timeout_seconds: int
    max_retries: int
    max_concurrency: int
    max_samples: int | None
    token_budget: int | None
    enabled: bool
    paused: bool
    last_triggered_at: datetime | None
    next_run_at: datetime | None
    created_at: datetime
    allow_live_candidate: bool = False
    trusted_live: bool = False


class TriggerIn(BaseModel):
    event_key: str | None = Field(default=None, max_length=120)
    trigger_kind: str = "MANUAL"


class ReleaseCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    candidate_label: str = ""
    plan_id: int | None = None
    candidate_job_id: int | None = None
    baseline_job_id: int | None = None
    tenant_id: int | None = None


class ReleaseDecideIn(BaseModel):
    decision: str
    reason: str = Field(min_length=1, max_length=500)


class ReportCreateIn(BaseModel):
    period_kind: str = "DAILY"
    window_start: datetime | None = None
    window_end: datetime | None = None


class OptimizationPatchIn(BaseModel):
    fix_status: str | None = None
    severity: str | None = None
    root_cause: str | None = None
    is_critical: bool | None = None
    dataset_kind: str | None = None
    fix_task_ref: str | None = None
    experiment_id: int | None = None
    expected_behavior: dict[str, Any] | None = None
    business_tags: list[str] | None = None
    resolve_event: str | None = None


class VerifyIn(BaseModel):
    eval_job_id: int
    case_result_id: int | None = None
    source_case_id: str | None = None
    git_commit_sha: str | None = None
    image_digest: str | None = None
    verification_class: str | None = None
    execution_kind: str | None = None
    candidate_job_id: int | None = None


@router.get("/eval/plans")
async def list_plans(
    principal: Principal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[list[PlanOut]]:
    rows = await EvalPlanService(db).list_plans(scope.ids)
    return ok([PlanOut.model_validate(row) for row in rows])


@router.post("/eval/plans")
async def create_plan(
    payload: PlanCreateIn, principal: AdminPrincipal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[PlanOut]:
    row = await EvalPlanService(db).create_plan(principal, scope.ids, payload.model_dump())
    return ok(PlanOut.model_validate(row), "已创建评测计划")


@router.patch("/eval/plans/{plan_id}")
async def patch_plan(
    plan_id: int,
    payload: PlanPatchIn,
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[PlanOut]:
    row = await EvalPlanService(db).patch_plan(
        principal, scope.ids, plan_id, payload.model_dump(exclude_none=True)
    )
    return ok(PlanOut.model_validate(row), "已更新评测计划")


@router.post("/eval/plans/{plan_id}/pause")
async def pause_plan(
    plan_id: int, principal: AdminPrincipal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[PlanOut]:
    row = await EvalPlanService(db).pause(principal, scope.ids, plan_id)
    return ok(PlanOut.model_validate(row), "已暂停")


@router.post("/eval/plans/{plan_id}/resume")
async def resume_plan(
    plan_id: int, principal: AdminPrincipal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[PlanOut]:
    row = await EvalPlanService(db).resume(principal, scope.ids, plan_id)
    return ok(PlanOut.model_validate(row), "已恢复")


@router.post("/eval/plans/{plan_id}/trigger")
async def trigger_plan(
    plan_id: int,
    payload: TriggerIn,
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[dict[str, Any]]:
    job = await EvalPlanService(db).trigger(
        principal,
        scope.ids,
        plan_id,
        trigger_kind=payload.trigger_kind or "MANUAL",
        event_key=payload.event_key,
    )
    if job is None:
        return ok({"job": None}, "未创建新任务")
    await worker.schedule_eval(job.id)
    return ok({"job_id": job.id, "status": job.status, "trigger_key": job.trigger_key}, "已触发评测")


@router.get("/eval/optimization/overview")
async def optimization_overview(
    principal: Principal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict[str, Any]]:
    return ok(await OptimizationLoopService(db).overview(scope.ids))


@router.post("/eval/regression-cases/{case_id}/to-sample")
async def convert_regression_to_sample(
    case_id: int,
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
    force: bool = Query(False),
) -> ApiResponse[dict[str, Any]]:
    sample = await OptimizationLoopService(db).convert_to_sample(
        principal, scope.ids, case_id, force=force
    )
    from app.services.governance_data import GovernanceDataService

    return ok(GovernanceDataService(db).sample_out(sample), "已转入治理样本")


@router.patch("/eval/regression-cases/{case_id}")
async def patch_regression_case(
    case_id: int,
    payload: OptimizationPatchIn,
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[dict[str, Any]]:
    row = await OptimizationLoopService(db).patch_case(
        principal, scope.ids, case_id, payload.model_dump(exclude_none=True)
    )
    return ok(regression_out(row), "已更新修复状态")


@router.post("/eval/regression-cases/{case_id}/verify")
async def verify_regression_case(
    case_id: int,
    payload: VerifyIn,
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[dict[str, Any]]:
    row = await OptimizationLoopService(db).mark_verified(
        principal, scope.ids, case_id, payload.model_dump()
    )
    return ok(regression_out(row), "已记录修复验证")


@router.post("/eval/regression-cases/{case_id}/experiment")
async def link_regression_experiment(
    case_id: int,
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
    experiment_id: int = Query(..., ge=1),
) -> ApiResponse[dict[str, Any]]:
    row = await OptimizationLoopService(db).link_experiment(
        principal, scope.ids, case_id, experiment_id
    )
    return ok(regression_out(row), "已关联实验；实验通过仍需验证待发布候选版本")


@router.post("/eval/candidates/scan")
async def scan_candidates(
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
    hours: int = Query(24, ge=1, le=168),
) -> ApiResponse[dict[str, int]]:
    stats = await CandidateDiscoveryService(db).scan(principal, scope.ids, hours=hours)
    return ok(stats, "已扫描候选案例")


@router.get("/eval/gates")
async def list_gate_results(
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> ApiResponse[PageOut[dict[str, Any]]]:
    from sqlalchemy import func, select

    from app.models.governance import QualityGateResult

    total = int(
        await db.scalar(
            select(func.count())
            .select_from(QualityGateResult)
            .where(QualityGateResult.tenant_id.in_(scope.ids))
        )
        or 0
    )
    rows = list(
        (
            await db.scalars(
                select(QualityGateResult)
                .where(QualityGateResult.tenant_id.in_(scope.ids))
                .order_by(QualityGateResult.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
    )
    return ok(
        PageOut(
            items=[
                {
                    "id": row.id,
                    "candidate_job_id": row.candidate_job_id,
                    "baseline_job_id": row.baseline_job_id,
                    "status": row.status,
                    "reason": row.reason,
                    "policy_version": row.policy_version,
                    "failed_rules": row.failed_rules,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                }
                for row in rows
            ],
            total=total,
            page=page,
            page_size=page_size,
        )
    )


@router.get("/eval/gates/query")
async def query_gate(
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
    candidate_job_id: int = Query(..., ge=1),
) -> ApiResponse[dict[str, Any]]:
    """供未来 CI/CD 查询最近一次门禁结果。不部署服务。"""
    row = await ReleaseAssessmentService(db).latest_gate(scope.ids, candidate_job_id)
    if row is None:
        return ok({"status": "INCONCLUSIVE", "reason": "尚未执行质量门禁"})
    return ok(
        {
            "id": row.id,
            "status": row.status,
            "reason": row.reason,
            "policy_version": row.policy_version,
            "failed_rules": row.failed_rules,
            "key_failures": row.key_failures,
            "metrics": row.metrics,
        }
    )


@router.post("/eval/releases")
async def create_release(
    payload: ReleaseCreateIn, principal: AdminPrincipal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict[str, Any]]:
    row = await ReleaseAssessmentService(db).create(principal, scope.ids, payload.model_dump())
    return ok(_release_out(row), "已创建发布评估")


@router.get("/eval/releases")
async def list_releases(
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> ApiResponse[PageOut[dict[str, Any]]]:
    rows, total = await ReleaseAssessmentService(db).list_assessments(scope.ids, page, page_size)
    return ok(PageOut(items=[_release_out(row) for row in rows], total=total, page=page, page_size=page_size))


@router.get("/eval/releases/{assessment_id}")
async def get_release(
    assessment_id: int, principal: Principal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict[str, Any]]:
    row = await ReleaseAssessmentService(db).get(assessment_id, scope.ids)
    return ok(_release_out(row))


@router.post("/eval/releases/{assessment_id}/evaluate")
async def evaluate_release(
    assessment_id: int, principal: AdminPrincipal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict[str, Any]]:
    row = await ReleaseAssessmentService(db).evaluate(principal, scope.ids, assessment_id)
    return ok(_release_out(row), "已执行门禁")


@router.post("/eval/releases/{assessment_id}/decide")
async def decide_release(
    assessment_id: int,
    payload: ReleaseDecideIn,
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[dict[str, Any]]:
    row = await ReleaseAssessmentService(db).decide(
        principal, scope.ids, assessment_id, decision=payload.decision, reason=payload.reason
    )
    return ok(_release_out(row), "已记录发布决策")


@router.post("/reports")
async def create_report(
    payload: ReportCreateIn, principal: AdminPrincipal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict[str, Any]]:
    row = await GovernanceReportService(db).generate(
        principal,
        scope.ids,
        period_kind=payload.period_kind,
        window_start=payload.window_start,
        window_end=payload.window_end,
    )
    return ok(_report_out(row), "已生成报告")


@router.get("/reports")
async def list_reports(
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> ApiResponse[PageOut[dict[str, Any]]]:
    rows, total = await GovernanceReportService(db).list_reports(scope.ids, page, page_size)
    return ok(PageOut(items=[_report_out(row, include_body=False) for row in rows], total=total, page=page, page_size=page_size))


@router.get("/reports/{report_id}")
async def get_report(
    report_id: int, principal: Principal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict[str, Any]]:
    row = await GovernanceReportService(db).get(report_id, scope.ids)
    return ok(_report_out(row, include_body=True))


def _release_out(row) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "candidate_label": row.candidate_label,
        "plan_id": row.plan_id,
        "tenant_id": row.tenant_id,
        "baseline_job_id": row.baseline_job_id,
        "candidate_job_id": row.candidate_job_id,
        "gate_result_id": row.gate_result_id,
        "status": row.status,
        "decision_reason": row.decision_reason,
        "security_blocking": row.security_blocking,
        "git_commit_sha": getattr(row, "git_commit_sha", None),
        "image_digest": getattr(row, "image_digest", None),
        "service_version": getattr(row, "service_version", None),
        "dataset_version": getattr(row, "dataset_version", None),
        "gate_policy_version": getattr(row, "gate_policy_version", None),
        "candidate_environment": getattr(row, "candidate_environment", None),
        "waiver_expires_at": row.waiver_expires_at.isoformat() if getattr(row, "waiver_expires_at", None) else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "decided_at": row.decided_at.isoformat() if row.decided_at else None,
    }


def _report_out(row, include_body: bool = True) -> dict[str, Any]:
    data = {
        "id": row.id,
        "title": row.title,
        "period_kind": row.period_kind,
        "window_start": row.window_start.isoformat() if row.window_start else None,
        "window_end": row.window_end.isoformat() if row.window_end else None,
        "status": row.status,
        "ai_assisted": row.ai_assisted,
        "data_gaps": row.data_gaps,
        "stats": row.stats,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }
    if include_body:
        data["content_markdown"] = row.content_markdown
        data["error_message"] = row.error_message
    return data
