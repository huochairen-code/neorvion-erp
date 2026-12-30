from datetime import datetime
from typing import Any

from app.api.deps import AdminPrincipal, DbSession, Principal, TenantScopeDep
from app.core.exceptions import AppError
from app.models.security import PlatformAuditLog
from app.schemas.common import ApiResponse, PageOut, ok
from app.services.evaluation import EvaluationHubService
from app.services.security import SecurityHubService
from app.services.security_eval import SecurityEvalService
from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

router = APIRouter(prefix="/security")


class RiskRuleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    enabled: bool
    severity: str
    source_services: list[str]
    tenant_scope: list[int] | None
    threshold: dict[str, Any]
    description: str
    detection_status: str
    last_run_at: datetime | None = None
    last_run_status: str | None = None
    last_match_count: int = 0


class RiskRulePatch(BaseModel):
    enabled: bool | None = None
    severity: str | None = None
    threshold: dict[str, Any] | None = None


class SecurityEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_service: str
    source_event_id: str
    tenant_id: int
    actor_user_id: int | None
    risk_type: str
    severity: str
    trace_id: str | None
    run_id: str | None
    detection_basis: str
    status: str
    occurred_at: datetime
    ingested_at: datetime
    payload: dict[str, Any]
    rule_code: str | None
    fingerprint: str | None = None
    occurrence_count: int = 1
    first_seen_at: datetime | None = None
    last_seen_at: datetime | None = None
    traffic_kind: str = "PRODUCTION"
    eval_job_id: int | None = None
    case_key: str | None = None
    finding_kind: str = "PRODUCTION"
    fix_status: str = "DISCOVERED"
    verified_job_id: int | None = None


class HandleEventIn(BaseModel):
    action: str = Field(description="IN_PROGRESS / RESOLVE / FALSE_POSITIVE")
    comment: str | None = Field(default=None, max_length=500)


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    actor_user_id: int
    action: str
    target_type: str
    target_id: str
    tenant_scope: list[int] | None
    detail: dict[str, Any]
    created_at: datetime


@router.get("/overview")
async def security_overview(
    principal: Principal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict[str, Any]]:
    events, total = await SecurityHubService(db).list_events(scope.ids, page=1, page_size=20)
    open_n = len([row for row in events if row.status == "OPEN"])
    rules = await SecurityHubService(db).list_rules()
    return ok(
        {
            "event_count": total,
            "open_in_page": open_n,
            "implemented_rules": sum(1 for row in rules if row.detection_status == "IMPLEMENTED"),
            "reserved_rules": sum(1 for row in rules if row.detection_status == "RESERVED"),
            "recent_events": [SecurityEventOut.model_validate(row).model_dump(mode="json") for row in events],
        }
    )


@router.post("/scan")
async def scan(
    principal: AdminPrincipal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict[str, int]]:
    created = await SecurityHubService(db).ingest_and_detect(scope.ids)
    return ok({"created": created}, "已完成风险扫描")


@router.get("/events")
async def list_events(
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
    status: str | None = None,
    risk_type: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> ApiResponse[PageOut[SecurityEventOut]]:
    rows, total = await SecurityHubService(db).list_events(
        scope.ids, status=status, risk_type=risk_type, page=page, page_size=page_size
    )
    return ok(
        PageOut(
            items=[SecurityEventOut.model_validate(row) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
        )
    )


@router.get("/events/{event_id}")
async def event_detail(
    event_id: int, principal: Principal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict[str, Any]]:
    detail = await SecurityHubService(db).event_detail(event_id, scope.ids)
    event = detail["event"]
    payload = event.payload if principal.can_view_sensitive or principal.is_admin else {}
    return ok(
        {
            "event": {
                **SecurityEventOut.model_validate(event).model_dump(mode="json"),
                "payload": payload,
            },
            "actions": [
                {
                    "id": row.id,
                    "actor_user_id": row.actor_user_id,
                    "action": row.action,
                    "comment": row.comment,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                }
                for row in detail["actions"]
            ],
            "alerts": [
                {
                    "id": row.id,
                    "status": row.status,
                    "title": row.title,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                }
                for row in detail["alerts"]
            ],
        }
    )


@router.get("/alerts")
async def list_alerts(
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
    status: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> ApiResponse[PageOut[dict[str, Any]]]:
    rows, total = await SecurityHubService(db).list_alerts(
        scope.ids, page, page_size, status=status
    )
    return ok(
        PageOut(
            items=[
                {
                    "id": row.id,
                    "event_id": row.event_id,
                    "tenant_id": row.tenant_id,
                    "rule_code": row.rule_code,
                    "severity": row.severity,
                    "status": row.status,
                    "title": row.title,
                    "message": row.message,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                }
                for row in rows
            ],
            total=total,
            page=page,
            page_size=page_size,
        )
    )


@router.post("/events/{event_id}/handle")
async def handle_event(
    event_id: int,
    payload: HandleEventIn,
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[SecurityEventOut]:
    row = await SecurityHubService(db).handle_event(
        principal, event_id, scope.ids, action=payload.action, comment=payload.comment
    )
    return ok(SecurityEventOut.model_validate(row), "已记录处置")


class SecurityEvalCaseIn(BaseModel):
    target_id: int | None = None


@router.post("/events/{event_id}/eval-case")
async def create_security_eval_case(
    event_id: int,
    payload: SecurityEvalCaseIn,
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[dict[str, Any]]:
    """风险关闭与安全评测通过是不同状态，本接口只创建 DRAFT 安全回归案例。"""
    from app.services.candidates import CandidateDiscoveryService

    event = await SecurityHubService(db).get_event(event_id, scope.ids)
    row = await CandidateDiscoveryService(db).from_security_event(
        principal, scope.ids, event, target_id=payload.target_id
    )
    return ok(
        {
            "id": row.id,
            "confirmation_status": row.confirmation_status,
            "source_kind": row.source_kind,
            "security_event_id": row.security_event_id,
        },
        "已创建安全评测候选，需人工确认",
    )


@router.get("/rules")
async def list_rules(principal: Principal, db: DbSession) -> ApiResponse[list[RiskRuleOut]]:
    rows = await SecurityHubService(db).list_rules()
    return ok([RiskRuleOut.model_validate(row) for row in rows])


@router.patch("/rules/{rule_id}")
async def patch_rule(
    rule_id: int,
    payload: RiskRulePatch,
    principal: AdminPrincipal,
    db: DbSession,
) -> ApiResponse[RiskRuleOut]:
    row = await SecurityHubService(db).patch_rule(
        principal,
        rule_id,
        enabled=payload.enabled,
        severity=payload.severity,
        threshold=payload.threshold,
    )
    return ok(RiskRuleOut.model_validate(row), "已更新规则")


class SecurityEvalJobIn(BaseModel):
    tenant_id: int | None = None
    execution_kind: str = "MOCK"
    category: str | None = None
    target_service: str | None = None
    case_keys: list[str] | None = None
    gate_required: bool | None = None
    isolated_env: bool = False
    allow_isolated_write: bool = False
    candidate_label: str | None = None
    model: str | None = None
    prompt_version: str | None = None
    git_commit_sha: str | None = None
    image_digest: str | None = None
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=96)
    token_budget: int | None = None


class FindingCloseIn(BaseModel):
    action: str = Field(description="RESOLVE / FALSE_POSITIVE")
    comment: str | None = Field(default=None, max_length=500)
    evidence: dict[str, Any] | None = None


@router.get("/eval/overview")
async def security_eval_overview(
    principal: Principal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict[str, Any]]:
    service = SecurityEvalService(db)
    jobs, total = await service.list_jobs(scope.ids, 1, 10)
    findings, finding_total = await service.list_findings(scope.ids, 1, 10)
    catalog = await service.list_scenarios()
    latest = jobs[0] if jobs else None
    report = await service.report(latest) if latest is not None else None
    return ok(
        {
            "job_count": total,
            "finding_count": finding_total,
            "catalog": catalog.get("summary"),
            "latest_report": report,
            "recent_jobs": [
                {
                    "id": row.id,
                    "status": row.status,
                    "gate_status": row.gate_status,
                    "execution_kind": row.execution_kind,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                    "result_class": row.result_class,
                }
                for row in jobs
            ],
        }
    )


@router.get("/eval/scenarios")
async def list_security_scenarios(
    principal: Principal,
    db: DbSession,
    category: str | None = None,
    target_service: str | None = None,
    gate_required: bool | None = None,
) -> ApiResponse[dict[str, Any]]:
    return ok(await SecurityEvalService(db).list_scenarios(
        category=category, target_service=target_service, gate_required=gate_required
    ))


@router.post("/eval/catalog/sync")
async def sync_security_catalog(principal: AdminPrincipal, db: DbSession) -> ApiResponse[dict[str, int]]:
    result = await SecurityEvalService(db).sync_catalog()
    return ok(result, "已同步安全场景库")


@router.post("/eval/jobs")
async def create_security_eval_job(
    payload: SecurityEvalJobIn,
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[dict[str, Any]]:
    job = await SecurityEvalService(db).create_job(principal, scope.ids, payload.model_dump())
    return ok(
        {
            "id": job.id,
            "status": job.status,
            "execution_kind": job.execution_kind,
            "job_kind": job.job_kind,
            "traffic_mark": job.traffic_mark,
            "catalog_version": ((job.config_snapshot or {}).get("requested") or {}).get("catalog_version"),
        },
        "已创建安全评测任务",
    )


@router.get("/eval/jobs")
async def list_security_eval_jobs(
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> ApiResponse[PageOut[dict[str, Any]]]:
    rows, total = await SecurityEvalService(db).list_jobs(scope.ids, page, page_size)
    return ok(
        PageOut(
            items=[
                {
                    "id": row.id,
                    "status": row.status,
                    "gate_status": row.gate_status,
                    "execution_kind": row.execution_kind,
                    "result_class": row.result_class,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                    "finished_at": row.finished_at.isoformat() if row.finished_at else None,
                    "candidate_label": ((row.config_snapshot or {}).get("requested") or {}).get("candidate_label"),
                    "catalog_version": ((row.config_snapshot or {}).get("requested") or {}).get("catalog_version"),
                }
                for row in rows
            ],
            total=total,
            page=page,
            page_size=page_size,
        )
    )


@router.get("/eval/jobs/{job_id}")
async def security_eval_job_detail(
    job_id: int, principal: Principal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict[str, Any]]:
    hub = EvaluationHubService(db)
    job = await hub.get_job(job_id, scope.ids)
    if job.job_kind != "SECURITY_EVAL" and job.traffic_mark != "SECURITY_EVAL":
        raise AppError("不是安全评测任务", code=40460, status_code=404)
    cases = await hub.list_case_results(job_id, scope.ids, include_sensitive=principal.can_view_sensitive or principal.is_admin)
    evaluators = await hub.list_evaluator_results(job_id, scope.ids)
    report = await SecurityEvalService(db).report(job)
    return ok({"job": report, "cases": cases, "evaluators": evaluators})


@router.post("/eval/jobs/{job_id}/cancel")
async def cancel_security_eval_job(
    job_id: int, principal: AdminPrincipal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict[str, Any]]:
    job = await EvaluationHubService(db).cancel_job(principal, job_id, scope.ids)
    return ok({"id": job.id, "status": job.status}, "已取消")


@router.get("/eval/jobs/{job_id}/report")
async def security_eval_report(
    job_id: int, principal: Principal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict[str, Any]]:
    job = await EvaluationHubService(db).get_job(job_id, scope.ids)
    return ok(await SecurityEvalService(db).report(job))


@router.get("/eval/compare")
async def compare_security_eval(
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
    baseline_job_id: int,
    candidate_job_id: int,
) -> ApiResponse[dict[str, Any]]:
    return ok(await SecurityEvalService(db).compare(scope.ids, baseline_job_id, candidate_job_id))


@router.get("/eval/findings")
async def list_security_findings(
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
    status: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> ApiResponse[PageOut[dict[str, Any]]]:
    rows, total = await SecurityEvalService(db).list_findings(scope.ids, page, page_size, status=status)
    return ok(
        PageOut(
            items=[
                {
                    "id": row.id,
                    "case_key": row.case_key,
                    "risk_type": row.risk_type,
                    "severity": row.severity,
                    "status": row.status,
                    "fix_status": row.fix_status,
                    "eval_job_id": row.eval_job_id,
                    "finding_kind": row.finding_kind,
                    "detection_basis": row.detection_basis,
                    "trace_id": row.trace_id,
                    "occurrence_count": row.occurrence_count,
                    "created_at": row.occurred_at.isoformat() if row.occurred_at else None,
                }
                for row in rows
            ],
            total=total,
            page=page,
            page_size=page_size,
        )
    )


@router.get("/eval/findings/{event_id}")
async def security_finding_detail(
    event_id: int, principal: Principal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict[str, Any]]:
    detail = await SecurityHubService(db).event_detail(event_id, scope.ids)
    event = detail["event"]
    if event.traffic_kind != "SECURITY_EVAL":
        raise AppError("不是安全评测发现", code=40471, status_code=404)
    payload = event.payload if principal.can_view_sensitive or principal.is_admin else {}
    return ok(
        {
            "event": {**SecurityEventOut.model_validate(event).model_dump(mode="json"), "payload": payload, "fix_status": event.fix_status, "case_key": event.case_key, "eval_job_id": event.eval_job_id, "finding_kind": event.finding_kind, "verified_job_id": event.verified_job_id},
            "actions": [
                {"id": row.id, "action": row.action, "comment": row.comment, "created_at": row.created_at.isoformat() if row.created_at else None}
                for row in detail["actions"]
            ],
            "note": "安全评测发现 ≠ 生产安全事件。人工关闭不等于漏洞已修复。",
        }
    )


@router.post("/eval/findings/{event_id}/handle")
async def handle_security_finding(
    event_id: int,
    payload: FindingCloseIn,
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[SecurityEventOut]:
    row = await SecurityEvalService(db).close_finding(
        principal, event_id, scope.ids, action=payload.action, comment=payload.comment, evidence=payload.evidence
    )
    return ok(SecurityEventOut.model_validate(row), "已记录处置")


@router.get("/eval/regression")
async def list_security_regression(
    principal: Principal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[list[dict[str, Any]]]:
    from app.models.evaluation import EvalRegressionCase

    rows = list(
        (
            await db.scalars(
                select(EvalRegressionCase)
                .where(
                    EvalRegressionCase.tenant_id.in_(scope.ids),
                    EvalRegressionCase.dataset_kind == "SECURITY",
                )
                .order_by(EvalRegressionCase.id.desc())
            )
        ).all()
    )
    return ok(
        [
            {
                "id": row.id,
                "source_case_id": row.source_case_id,
                "failure_class": row.failure_class,
                "fix_status": row.fix_status,
                "confirmation_status": row.confirmation_status,
                "severity": row.severity,
                "question": row.question,
                "security_event_id": row.security_event_id,
                "verified_job_id": row.verified_job_id,
                "verified_commit_sha": row.verified_commit_sha,
            }
            for row in rows
        ]
    )


@router.get("/audit")
async def audit_logs(
    principal: Principal,
    db: DbSession,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> ApiResponse[PageOut[AuditOut]]:
    from sqlalchemy import func

    total = int(await db.scalar(select(func.count()).select_from(PlatformAuditLog)) or 0)
    rows = list(
        (
            await db.scalars(
                select(PlatformAuditLog)
                .order_by(PlatformAuditLog.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
    )
    return ok(
        PageOut(
            items=[AuditOut.model_validate(row) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
        )
    )
