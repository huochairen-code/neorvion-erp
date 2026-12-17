from fastapi import APIRouter

from app.api.deps import DbSession, Principal, TenantScopeDep
from app.schemas.common import ApiResponse, ok
from app.services.data_sync import DataSyncService
from app.services.evaluation import EvaluationHubService
from app.services.metrics import MetricsQueryService
from app.services.security import SecurityHubService


router = APIRouter()


@router.get("/overview")
async def platform_overview(
    principal: Principal, db: DbSession, scope: TenantScopeDep
) -> ApiResponse[dict]:
    sources = await DataSyncService(db).list_sources()
    metrics = await MetricsQueryService(db).overview(scope.ids)
    targets = await EvaluationHubService(db).list_targets(scope.ids)
    _, eval_jobs = await EvaluationHubService(db).list_jobs(scope.ids, 1, 1)
    _, security_total = await SecurityHubService(db).list_events(scope.ids, page=1, page_size=1)
    rules = await SecurityHubService(db).list_rules()
    return ok(
        {
            "principal": {
                "user_id": principal.user_id,
                "display_name": principal.display_name,
                "platform_role": principal.platform_role,
            },
            "tenant_count": len(scope.ids),
            "sources": [
                {
                    "service_code": row.service_code,
                    "status": row.status,
                    "last_sync_at": row.last_sync_at.isoformat() if row.last_sync_at else None,
                    "last_error": row.last_error,
                }
                for row in sources
            ],
            "metrics": metrics,
            "eval_target_count": len(targets),
            "eval_job_count": eval_jobs,
            "security_event_count": security_total,
            "implemented_rules": sum(1 for row in rules if row.detection_status == "IMPLEMENTED"),
        }
    )
