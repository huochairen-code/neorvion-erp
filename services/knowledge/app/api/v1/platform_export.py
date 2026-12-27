"""Platform 只读导出与评测调度。评测仍走 Knowledge 现有执行器，不改写真实知识库。"""

from collections.abc import AsyncIterator
import hashlib
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.evaluation import _result_out, _run_out, _schedule_eval_run
from app.core.config import settings
from app.core.exceptions import AppError
from app.core.permissions import PermissionCode
from app.core.tenant import TenantContext
from app.db.session import open_tenant_session
from app.models.rag import RetrievalLog
from app.services.feedback import FeedbackService
from app.repositories.evaluation import EvaluationRepository
from app.schemas.common import ApiResponse, ok
from app.schemas.evaluation import CaseCreateIn
from app.services.documents import DocumentService
from app.services.evaluation import EvaluationService
from app.services.evaluation_run import EvaluationRunService
from app.services.usage_stats import UsageStatsService

router = APIRouter(prefix="/internal/platform", tags=["platform-export"])


def _require_export_key(
    x_internal_key: str | None = Header(default=None, alias="X-Internal-Key"),
) -> None:
    expected = (settings.iam_internal_key or "").strip()
    if not expected or not x_internal_key or x_internal_key != expected:
        raise AppError("内部导出密钥无效", code=40331, status_code=403)


def _parse_tenant_id(x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID")) -> int:
    if not x_tenant_id or not x_tenant_id.strip():
        raise AppError("缺少租户上下文", code=40030, status_code=400)
    try:
        tenant_id = int(x_tenant_id.strip())
    except ValueError as exc:
        raise AppError("租户上下文无效", code=40030, status_code=400) from exc
    if tenant_id <= 0:
        raise AppError("租户上下文无效", code=40030, status_code=400)
    return tenant_id


async def get_export_db(
    _: Annotated[None, Depends(_require_export_key)],
    tenant_id: Annotated[int, Depends(_parse_tenant_id)],
) -> AsyncIterator[AsyncSession]:
    session = open_tenant_session(tenant_id)
    try:
        yield session
    finally:
        await session.close()


ExportDb = Annotated[AsyncSession, Depends(get_export_db)]
ExportTenantId = Annotated[int, Depends(_parse_tenant_id)]


def _export_context(tenant_id: int, actor_user_id: int = 0) -> TenantContext:
    return TenantContext(
        user_id=actor_user_id or 0,
        tenant_id=tenant_id,
        member_id=0,
        is_owner=True,
        role="PLATFORM",
        permission_codes=frozenset(
            {
                PermissionCode.KNOWLEDGE_READ.value,
                PermissionCode.KNOWLEDGE_CREATE.value,
                PermissionCode.KNOWLEDGE_UPDATE.value,
            }
        ),
        subject_type="SERVICE",
        authz_source="platform-export",
    )


@router.get("/health")
async def export_health(
    _: Annotated[None, Depends(_require_export_key)],
) -> ApiResponse[dict[str, str]]:
    return ok({"service": "knowledge", "export": "ready"})


@router.get("/metrics")
async def export_metrics(
    session: ExportDb,
    tenant_id: ExportTenantId,
    days: int = Query(default=7, ge=1, le=90),
) -> ApiResponse[dict[str, Any]]:
    context = _export_context(tenant_id)
    overview = await DocumentService(session, context).overview()
    usage = await UsageStatsService(session, context).overview(days)
    return ok(
        {
            "tenant_id": tenant_id,
            "source_service": "knowledge",
            "overview": overview.model_dump(mode="json"),
            "usage": usage.model_dump(mode="json"),
        }
    )


@router.get("/retrieval-logs")
async def export_retrieval_logs(
    session: ExportDb,
    tenant_id: ExportTenantId,
    cursor: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=200),
    updated_after: str | None = Query(default=None),
    id_after: int = Query(default=0, ge=0),
) -> ApiResponse[dict[str, Any]]:
    stmt = select(RetrievalLog).where(RetrievalLog.tenant_id == tenant_id)
    if updated_after:
        try:
            since = datetime.fromisoformat(updated_after.replace("Z", "+00:00"))
        except ValueError:
            since = None
        if since is not None:
            from sqlalchemy import and_, or_

            stmt = stmt.where(
                or_(
                    RetrievalLog.updated_at > since,
                    and_(RetrievalLog.updated_at == since, RetrievalLog.id > id_after),
                )
            )
        else:
            stmt = stmt.where(RetrievalLog.id > cursor)
    else:
        stmt = stmt.where(RetrievalLog.id > cursor)
    rows = list((await session.scalars(stmt.order_by(RetrievalLog.id.asc()).limit(limit))).all())
    items = []
    for row in rows:
        query = row.query or ""
        stages = row.stages or {}
        items.append(
            {
                "source_record_id": str(row.id),
                "tenant_id": tenant_id,
                "event_type": "knowledge.retrieval",
                "occurred_at": row.created_at.isoformat() if row.created_at else None,
                "source_updated_at": row.updated_at.isoformat() if row.updated_at else None,
                "trace_id": row.request_id,
                "run_id": str(row.message_id) if row.message_id else None,
                "span_id": f"retrieval:{row.id}",
                "operation_name": f"retrieval.{row.strategy}",
                "payload": {
                    "strategy": row.strategy,
                    "latency_ms": row.latency_ms,
                    "knowledge_base_ids": list(row.knowledge_base_ids or []),
                    "user_id": row.user_id,
                    "conversation_id": row.conversation_id,
                    "params": row.params or {},
                    "rerank_applied": stages.get("rerank_applied"),
                    "rerank_degraded": stages.get("rerank_degraded"),
                    "vector_ms": stages.get("vector_ms"),
                    "keyword_ms": stages.get("keyword_ms"),
                    "rerank_ms": stages.get("rerank_ms"),
                    "otel_trace_id": stages.get("otel_trace_id"),
                    "query_preview": query[:80],
                    "query_hash": hashlib.sha256(query.encode("utf-8")).hexdigest()[:16],
                },
            }
        )
    next_cursor = rows[-1].id if rows else cursor
    return ok({"items": items, "next_cursor": next_cursor, "has_more": len(rows) == limit})


@router.get("/feedbacks")
async def export_feedbacks(
    session: ExportDb,
    tenant_id: ExportTenantId,
    cursor: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=200),
) -> ApiResponse[Any]:
    items, next_cursor = await FeedbackService(session, _export_context(tenant_id)).export_page(
        cursor, limit
    )
    return ok({"items": items, "next_cursor": next_cursor, "has_more": len(items) == limit})


@router.get("/evaluation/datasets")
async def export_datasets(
    session: ExportDb,
    tenant_id: ExportTenantId,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
) -> ApiResponse[Any]:
    data = await EvaluationService(session, _export_context(tenant_id)).list_datasets(
        None, page, page_size
    )
    return ok(data.model_dump(mode="json"))


@router.post("/evaluation/datasets/{dataset_id}/cases")
async def add_evaluation_case(
    dataset_id: int,
    payload: CaseCreateIn,
    session: ExportDb,
    tenant_id: ExportTenantId,
    actor_user_id: int = Query(default=0, ge=0),
) -> ApiResponse[Any]:
    """Platform 确认回归案例后写入本租户数据集工作稿。"""
    row = await EvaluationService(session, _export_context(tenant_id, actor_user_id)).create_case(
        dataset_id, payload
    )
    return ok(row.model_dump(mode="json"), "已写入评测案例")


@router.post("/evaluation/datasets/{dataset_id}/freeze")
async def freeze_evaluation_dataset(
    dataset_id: int,
    session: ExportDb,
    tenant_id: ExportTenantId,
    actor_user_id: int = Query(default=0, ge=0),
) -> ApiResponse[Any]:
    """冻结新版本。不改写已有冻结快照。"""
    row = await EvaluationService(session, _export_context(tenant_id, actor_user_id)).freeze_version(
        dataset_id
    )
    return ok(
        {
            "id": row.id,
            "version": row.version,
            "dataset_id": row.dataset_id,
            "case_count": row.case_count,
        },
        "已冻结数据集版本",
    )


@router.get("/evaluation/experiments")
async def export_experiments(
    session: ExportDb,
    tenant_id: ExportTenantId,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
) -> ApiResponse[Any]:
    data = await EvaluationService(session, _export_context(tenant_id)).list_experiments(
        dataset_id=None, page=page, page_size=page_size
    )
    return ok(data.model_dump(mode="json"))


class ExperimentRunOverride(BaseModel):
    evaluate_generation: bool | None = None
    coverage_scope: str | None = None
    strategy: str | None = None
    top_k: int | None = None
    candidate_k: int | None = None
    vector_k: int | None = None
    keyword_k: int | None = None
    rrf_k: int | None = None
    similarity_threshold: float | None = None
    rerank: bool | None = None
    context_budget_chars: int | None = None
    generation_prompt: str | None = None
    prompt_version: str | None = None
    prompt_hash: str | None = None
    chat_model: str | None = None
    case_ids: list[int] | None = None
    experiment_override_keys: list[str] | None = None


@router.post("/evaluation/experiments/{experiment_id}/run")
async def start_experiment_run(
    experiment_id: int,
    session: ExportDb,
    tenant_id: ExportTenantId,
    background: BackgroundTasks,
    actor_user_id: int = Query(default=0, ge=0),
    payload: ExperimentRunOverride | None = None,
) -> ApiResponse[Any]:
    context = _export_context(tenant_id, actor_user_id)
    overrides = {}
    if payload is not None:
        data = payload.model_dump(exclude_unset=True)
        for key, value in data.items():
            if value is not None:
                overrides[key] = value
    row = await EvaluationRunService(session, context).start(
        experiment_id, config_overrides=overrides or None
    )
    _schedule_eval_run(background, row.id)
    return ok(_run_out(row).model_dump(mode="json"), "已排队评测")


@router.post("/evaluation/runs/{run_id}/cancel")
async def export_cancel_run(
    run_id: int,
    session: ExportDb,
    tenant_id: ExportTenantId,
    actor_user_id: int = Query(default=0, ge=0),
) -> ApiResponse[Any]:
    row = await EvaluationRunService(session, _export_context(tenant_id, actor_user_id)).cancel(run_id)
    return ok(_run_out(row).model_dump(mode="json"), "已请求取消")


@router.get("/evaluation/runs/{run_id}")
async def export_run(
    run_id: int,
    session: ExportDb,
    tenant_id: ExportTenantId,
) -> ApiResponse[Any]:
    repo = EvaluationRepository(session, tenant_id)
    row = await repo.get_run(run_id)
    if row is None:
        raise AppError("评测任务不存在或不可访问", code=40483, status_code=404)
    names = await repo.experiment_names([row.experiment_id])
    return ok(
        EvaluationService._run_out(row, experiment_name=names.get(row.experiment_id)).model_dump(
            mode="json"
        )
    )


@router.get("/evaluation/runs/{run_id}/results")
async def export_run_results(
    run_id: int,
    session: ExportDb,
    tenant_id: ExportTenantId,
) -> ApiResponse[list[dict[str, Any]]]:
    repo = EvaluationRepository(session, tenant_id)
    run = await repo.get_run(run_id)
    if run is None:
        raise AppError("评测任务不存在或不可访问", code=40483, status_code=404)
    rows = await repo.list_results(run.id)
    version = await repo.get_version(run.dataset_id, run.dataset_version)
    expected_by_id: dict[int, str | None] = {}
    for case in ((version.snapshot or {}).get("cases") or []) if version is not None else []:
        try:
            expected_by_id[int(case["id"])] = case.get("expected_answer")
        except (KeyError, TypeError, ValueError):
            continue
    return ok(
        [_result_out(item, expected_by_id.get(item.case_id)).model_dump(mode="json") for item in rows]
    )
