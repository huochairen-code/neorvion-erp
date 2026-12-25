from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.api.deps import AdminPrincipal, DbSession, Principal, TenantScopeDep
from app.schemas.common import ApiResponse, PageOut, ok
from app.services.governance_data import GovernanceDataService
from app.tasks import worker

router = APIRouter(prefix="/data/governance")


class ManualSampleIn(BaseModel):
    tenant_id: int
    source_service: str = "copilot"
    sample_kind: str = "COPILOT"
    user_question: str = Field(min_length=1, max_length=4000)
    actual_answer: str = ""
    expected_answer: str = ""
    trace_id: str | None = None
    run_id: str | None = None
    source_record_id: str | None = None


class TraceCollectIn(BaseModel):
    source_service: str
    tenant_id: int
    trace_id: str = Field(min_length=1, max_length=128)
    note: str = ""


class AnnotateIn(BaseModel):
    payload: dict[str, Any]
    expected_version: int | None = None
    submit_review: bool = False


class ReviewIn(BaseModel):
    decision: str
    comment: str = ""
    expected_version: int | None = None


class PublishIn(BaseModel):
    target_id: int
    freeze: bool = True
    expected_version: int | None = None


@router.get("/overview")
async def governance_overview(
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
    source_service: str | None = None,
    days: int = Query(30, ge=1, le=180),
) -> ApiResponse[dict[str, Any]]:
    data = await GovernanceDataService(db).dashboard(scope.ids, source_service=source_service, days=days)
    return ok(data)


@router.get("/feedbacks")
async def list_feedbacks(
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    rating: str | None = None,
    source_service: str | None = None,
    reason: str | None = None,
) -> ApiResponse[PageOut[dict[str, Any]]]:
    rows, total = await GovernanceDataService(db).list_feedbacks(
        scope.ids, page, page_size, rating=rating, source_service=source_service, reason=reason
    )
    items = [
        {
            "id": row.id,
            "source_service": row.source_service,
            "tenant_id": row.tenant_id,
            "rating": row.rating,
            "reason": row.reason,
            "comment": row.comment,
            "user_question": row.user_question if principal.can_view_sensitive else "[REDACTED_IO]",
            "assistant_answer": row.assistant_answer if principal.can_view_sensitive else "[REDACTED_IO]",
            "trace_id": row.trace_id,
            "run_id": row.run_id,
            "conversation_id": row.conversation_id,
            "message_id": row.message_id,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
        for row in rows
    ]
    return ok(PageOut(items=items, total=total, page=page, page_size=page_size))


@router.get("/samples")
async def list_samples(
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: str | None = None,
    source_kind: str | None = None,
    source_service: str | None = None,
    q: str | None = None,
) -> ApiResponse[PageOut[dict[str, Any]]]:
    service = GovernanceDataService(db)
    rows, total = await service.list_samples(
        scope.ids, page, page_size, status=status, source_kind=source_kind, source_service=source_service, q=q
    )
    return ok(
        PageOut(
            items=[service.sample_out(row, include_io=principal.can_view_sensitive) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
        )
    )


@router.get("/samples/{sample_id}")
async def get_sample(
    sample_id: int, principal: Principal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict[str, Any]]:
    return ok(await GovernanceDataService(db).get_sample(principal, scope.ids, sample_id))


@router.post("/samples/from-trace")
async def collect_from_trace(
    payload: TraceCollectIn, principal: AdminPrincipal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict[str, Any]]:
    sample = await GovernanceDataService(db).collect_from_trace(
        principal,
        scope.ids,
        source_service=payload.source_service,
        tenant_id=payload.tenant_id,
        trace_id=payload.trace_id,
        note=payload.note,
    )
    return ok(GovernanceDataService(db).sample_out(sample), "已加入待治理样本")


@router.post("/samples")
async def collect_manual(
    payload: ManualSampleIn, principal: AdminPrincipal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict[str, Any]]:
    sample = await GovernanceDataService(db).collect_manual(principal, scope.ids, payload.model_dump())
    return ok(GovernanceDataService(db).sample_out(sample), "已创建样本")


@router.post("/samples/ingest-failures")
async def ingest_failures(
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
    hours: int = Query(24, ge=1, le=168),
) -> ApiResponse[dict[str, int]]:
    count = await GovernanceDataService(db).ingest_failures(principal, scope.ids, hours=hours)
    return ok({"created_or_updated": count}, "已扫描失败记录")


@router.post("/samples/{sample_id}/clean")
async def enqueue_clean(
    sample_id: int, principal: AdminPrincipal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict[str, Any]]:
    job = await GovernanceDataService(db).enqueue_clean(principal, scope.ids, sample_id)
    await worker.schedule_clean(job.id)
    return ok({"job_id": job.id, "status": job.status}, "已排队清洗")


@router.post("/clean-jobs/{job_id}/retry")
async def retry_clean(
    job_id: int, principal: AdminPrincipal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict[str, Any]]:
    job = await GovernanceDataService(db).retry_clean(principal, scope.ids, job_id)
    await worker.schedule_clean(job.id)
    return ok({"job_id": job.id, "status": job.status}, "已重试清洗")


@router.post("/samples/{sample_id}/suggest")
async def suggest_annotation(
    sample_id: int, principal: AdminPrincipal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict[str, Any]]:
    return ok(await GovernanceDataService(db).suggest(principal, scope.ids, sample_id), "已生成预标注建议")


@router.post("/samples/{sample_id}/annotate")
async def annotate_sample(
    sample_id: int,
    payload: AnnotateIn,
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[dict[str, Any]]:
    sample = await GovernanceDataService(db).annotate(
        principal,
        scope.ids,
        sample_id,
        payload.payload,
        expected_version=payload.expected_version,
        origin="HUMAN",
        confirmed=True,
        submit_review=payload.submit_review,
    )
    return ok(GovernanceDataService(db).sample_out(sample), "已保存标注")


@router.post("/samples/{sample_id}/review")
async def review_sample(
    sample_id: int,
    payload: ReviewIn,
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[dict[str, Any]]:
    sample = await GovernanceDataService(db).review(
        principal,
        scope.ids,
        sample_id,
        decision=payload.decision,
        comment=payload.comment,
        expected_version=payload.expected_version,
    )
    return ok(GovernanceDataService(db).sample_out(sample), "已记录审核")


@router.post("/samples/{sample_id}/publish")
async def publish_sample(
    sample_id: int,
    payload: PublishIn,
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[dict[str, Any]]:
    pub = await GovernanceDataService(db).publish(
        principal,
        scope.ids,
        sample_id,
        target_id=payload.target_id,
        freeze=payload.freeze,
        expected_version=payload.expected_version,
    )
    return ok(
        {
            "id": pub.id,
            "sample_id": pub.sample_id,
            "target_id": pub.target_id,
            "source_dataset_id": pub.source_dataset_id,
            "source_case_id": pub.source_case_id,
            "source_dataset_version": pub.source_dataset_version,
            "frozen": pub.frozen,
        },
        "已发布到评测集",
    )
