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
