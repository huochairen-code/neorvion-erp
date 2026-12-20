from datetime import datetime
from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict

from app.api.deps import AdminPrincipal, DbSession, Principal, TenantScopeDep
from app.models.data import DataSource, MetricSnapshot, RuntimeEvent, SyncJob
from app.schemas.common import ApiResponse, PageOut, ok
from app.services.data_sync import DataSyncService
from app.services.metrics import MetricsQueryService
from app.tasks import worker

router = APIRouter(prefix="/data")


class DataSourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    service_code: str
    service_type: str
    display_name: str
    base_url: str
    status: str
    last_sync_at: datetime | None
    last_sync_status: str | None
    last_error: str | None


class SyncJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_service: str
    trigger: str
    status: str
    actor_user_id: int | None
    tenant_ids: list[int]
    error_message: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    attempt: int = 0
    stats: dict[str, Any] = {}


class MetricOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_service: str
    tenant_id: int
    metric_key: str
    metric_value: float | None
    currency: str | None
    unit: str | None
    availability: str
    unavailable_reason: str | None
    captured_at: datetime
    window_start: datetime
    window_end: datetime


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_service: str
    source_record_id: str
    tenant_id: int
    event_type: str
    occurred_at: datetime
    ingested_at: datetime
    trace_id: str | None
    run_id: str | None
    payload: dict[str, Any]
    status: str | None = None
    duration_ms: int | None = None
    operation_name: str | None = None
    span_id: str | None = None


@router.get("/sources")
async def list_sources(principal: Principal, db: DbSession) -> ApiResponse[list[DataSourceOut]]:
    rows = await DataSyncService(db).list_sources()
    return ok([DataSourceOut.model_validate(row) for row in rows])


@router.post("/sources/{service_code}/sync")
async def trigger_sync(
    service_code: str,
    principal: AdminPrincipal,
    db: DbSession,
    scope: TenantScopeDep,
) -> ApiResponse[SyncJobOut]:
    job = await DataSyncService(db).enqueue_sync(
        principal, source_service=service_code, tenant_ids=scope.ids
    )
    await worker.schedule_sync(job.id)
    return ok(SyncJobOut.model_validate(job), "已排队同步")


@router.get("/sync-jobs")
async def sync_jobs(
    principal: Principal,
    db: DbSession,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> ApiResponse[PageOut[SyncJobOut]]:
    rows, total = await DataSyncService(db).list_jobs(page, page_size)
    return ok(
        PageOut(
            items=[SyncJobOut.model_validate(row) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
        )
    )


@router.post("/sync-jobs/{job_id}/retry")
async def retry_sync(
    job_id: int,
    principal: AdminPrincipal,
    db: DbSession,
) -> ApiResponse[SyncJobOut]:
    from app.tasks import worker

    job = await DataSyncService(db).retry_job(principal, job_id)
    await worker.schedule_sync(job.id)
    return ok(SyncJobOut.model_validate(job), "已重新排队同步")


@router.get("/sync-health")
async def sync_health(
    principal: Principal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict[str, Any]]:
    return ok(await DataSyncService(db).health(scope.ids))


@router.get("/overview")
async def data_overview(
    principal: Principal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict[str, Any]]:
    sources = await DataSyncService(db).list_sources()
    overview = await MetricsQueryService(db).overview(scope.ids)
    return ok(
        {
            "sources": [DataSourceOut.model_validate(row).model_dump(mode="json") for row in sources],
            "metrics": overview,
            "tenant_ids": scope.ids,
        }
    )


@router.get("/metrics")
async def metrics(
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
    source_service: str | None = None,
) -> ApiResponse[list[MetricOut]]:
    rows = await MetricsQueryService(db).latest_by_service(scope.ids, source_service)
    return ok(
        [
            MetricOut(
                id=row.id,
                source_service=row.source_service,
                tenant_id=row.tenant_id,
                metric_key=row.metric_key,
                metric_value=float(row.metric_value) if row.metric_value is not None else None,
                currency=row.currency,
                unit=row.unit,
                availability=row.availability,
                unavailable_reason=row.unavailable_reason,
                captured_at=row.captured_at,
                window_start=row.window_start,
                window_end=row.window_end,
            )
            for row in rows
        ]
    )


@router.get("/events")
async def events(
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
    source_service: str | None = None,
    event_type: str | None = None,
    run_id: str | None = None,
    trace_id: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> ApiResponse[PageOut[EventOut]]:
    rows, total = await MetricsQueryService(db).list_events(
        scope.ids,
        source_service=source_service,
        event_type=event_type,
        run_id=run_id,
        trace_id=trace_id,
        page=page,
        page_size=page_size,
    )
    return ok(
        PageOut(
            items=[EventOut.model_validate(row) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
        )
    )
