from datetime import datetime
from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import AdminPrincipal, DbSession, Principal, TenantScopeDep
from app.models.security import PlatformAuditLog, RiskRule, SecurityEvent
from app.schemas.common import ApiResponse, PageOut, ok
from app.services.security import SecurityHubService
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
) -> ApiResponse[SecurityEventOut]:
    row = await SecurityHubService(db).get_event(event_id, scope.ids)
    return ok(SecurityEventOut.model_validate(row))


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
