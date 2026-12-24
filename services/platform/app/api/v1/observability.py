from fastapi import APIRouter, Query

from app.api.deps import DbSession, Principal, TenantScopeDep
from app.schemas.common import PageOut, ok
from app.services.observability import ObservabilityService
from app.services.scope import ScopeService

router = APIRouter(prefix="/data")


@router.get("/traces")
async def list_traces(
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
    source_service: str | None = None,
    status: str | None = None,
    trace_id: str | None = None,
    run_id: str | None = None,
    request_type: str | None = None,
    execution_source: str | None = None,
    otel_trace_id: str | None = None,
    has_error: bool | None = None,
    min_duration_ms: int | None = Query(None, ge=0),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    rows, total = await ObservabilityService(db).list_traces(
        scope.ids,
        source_service=source_service,
        status=status,
        trace_id=trace_id,
        run_id=run_id,
        request_type=request_type,
        execution_source=execution_source,
        otel_trace_id=otel_trace_id,
        has_error=has_error,
        min_duration_ms=min_duration_ms,
        page=page,
        page_size=page_size,
    )
    return ok(
        PageOut(
            items=[
                {
                    "tenant_id": row.tenant_id,
                    "source_service": row.source_service,
                    "trace_id": row.trace_id,
                    "otel_trace_id": row.otel_trace_id,
                    "view_kind": row.view_kind,
                    "request_type": row.request_type,
                    "execution_source": row.execution_source,
                    "run_id": row.run_id,
                    "status": row.status,
                    "started_at": row.started_at.isoformat() if row.started_at else None,
                    "duration_ms": row.duration_ms,
                    "token_usage": row.token_usage,
                    "estimated_cost": float(row.estimated_cost) if row.estimated_cost is not None else None,
                    "error_message": row.error_message,
                }
                for row in rows
            ],
            total=total,
            page=page,
            page_size=page_size,
        )
    )


@router.get("/traces/{source_service}/{tenant_id}/{trace_id}")
async def trace_detail(
    source_service: str,
    tenant_id: int,
    trace_id: str,
    principal: Principal,
    db: DbSession,
):
    # Path tenant_id cannot share TenantScopeDep (that injects Query tenant_id).
    scope_ids = await ScopeService().resolve_tenant_ids(principal, tenant_id)
    include_io = principal.can("trace:io:read") or principal.is_admin
    return ok(
        await ObservabilityService(db).get_trace(
            scope_ids,
            source_service=source_service,
            tenant_id=tenant_id,
            trace_id=trace_id,
            include_io=include_io,
        )
    )


@router.get("/performance")
async def performance(
    principal: Principal,
    db: DbSession,
    scope: TenantScopeDep,
    hours: int = Query(24, ge=1, le=168),
    source_service: str | None = None,
):
    return ok(
        await ObservabilityService(db).performance(
            scope.ids, hours=hours, source_service=source_service
        )
    )
