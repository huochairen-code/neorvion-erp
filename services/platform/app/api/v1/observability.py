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
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    rows, total = await ObservabilityService(db).list_traces(
        scope.ids,
        source_service=source_service,
        status=status,
        trace_id=trace_id,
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
                    "view_kind": row.view_kind,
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
):
    return ok(await ObservabilityService(db).performance(scope.ids, hours=hours))
