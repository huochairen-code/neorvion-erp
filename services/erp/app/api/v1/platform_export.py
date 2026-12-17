"""Platform 只读导出。用内部密钥打开租户会话，不把 ERP 写权限交给 Platform。"""

from collections.abc import Generator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.tenant import TenantContext
from app.db.session import open_tenant_session
from app.schemas.common import ApiResponse, ok
from app.services.analytics import AnalyticsService

router = APIRouter(prefix="/internal/platform", tags=["platform-export"])


def _require_export_key(
    x_internal_key: str | None = Header(default=None, alias="X-Internal-Key"),
) -> None:
    expected = (settings.iam_internal_key or settings.internal_service_key or "").strip()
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


def get_export_db(
    _: Annotated[None, Depends(_require_export_key)],
    tenant_id: Annotated[int, Depends(_parse_tenant_id)],
) -> Generator[Session, None, None]:
    session = open_tenant_session(tenant_id)
    try:
        yield session
    finally:
        session.close()


ExportDb = Annotated[Session, Depends(get_export_db)]
ExportTenantId = Annotated[int, Depends(_parse_tenant_id)]


def _export_context(tenant_id: int) -> TenantContext:
    return TenantContext(
        user_id=0,
        tenant_id=tenant_id,
        member_id=0,
        is_owner=True,
        role="PLATFORM",
        subject_type="SERVICE",
        authz_source="platform-export",
    )


@router.get("/health")
def export_health(_: Annotated[None, Depends(_require_export_key)]) -> ApiResponse[dict[str, str]]:
    return ok({"service": "erp", "export": "ready"})


@router.get("/metrics")
def export_metrics(
    session: ExportDb,
    tenant_id: ExportTenantId,
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
) -> ApiResponse[dict[str, Any]]:
    """复用 AnalyticsService.overview，不复制业务表。金额带币种，禁止跨币种相加。"""
    data = AnalyticsService(session, _export_context(tenant_id)).overview(
        start_date, end_date, None, 10
    )
    payload = data.model_dump(mode="json")
    return ok(
        {
            "tenant_id": tenant_id,
            "source_service": "erp",
            "metrics": payload,
            "currency_note": "不同币种销售额不得直接相加；以源服务报表口径为准。",
        }
    )
