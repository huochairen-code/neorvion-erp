"""Platform 只读导出与评测调度。不向 Platform 开放用户 Copilot API 或写工具。"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.permissions import PermissionCode
from app.core.tenant import TenantContext
from app.db.session import open_tenant_session
from app.models.agent_trace import AgentRun, AgentTaskRun
from app.models.conversation import Message, ToolRun
from app.services.feedback import FeedbackService
from app.models.ecosystem import SkillRun
from app.models.evaluation import ModelCall
from app.models.governance import AIGovernanceAudit
from app.schemas.common import ApiResponse, ok
from app.schemas.evaluation import (
    EvaluationCaseCreate,
    EvaluationCaseFromRunCreate,
    EvaluationReleaseGateCreate,
    EvaluationRunCreate,
)
from app.services.evaluations import AgentEvaluationService
from app.tasks.evaluation_queue import enqueue_evaluation

router = APIRouter(prefix="/internal/platform", tags=["platform-export"])

_PERMISSION_DENIED_CODES = frozenset({40372, 40373, 40374, 40378, 40379, 40383})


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
        permission_codes=frozenset(item.value for item in PermissionCode),
        is_platform_admin=True,
        subject_type="SERVICE",
        authz_source="platform-export",
    )


@router.get("/health")
async def export_health(
    _: Annotated[None, Depends(_require_export_key)],
) -> ApiResponse[dict[str, str]]:
    return ok({"service": "copilot", "export": "ready"})


@router.get("/metrics")
async def export_metrics(
    session: ExportDb,
    tenant_id: ExportTenantId,
    days: int = Query(default=7, ge=1, le=90),
) -> ApiResponse[dict[str, Any]]:
    """聚合 Agent / Tool / Model 运行指标。成本来自 model_calls.estimated_cost，标明估算。"""
    since = datetime.now(UTC) - timedelta(days=days)
    total = await session.scalar(
        select(func.count())
        .select_from(AgentRun)
        .where(AgentRun.tenant_id == tenant_id, AgentRun.started_at >= since)
    )
    succeeded = await session.scalar(
        select(func.count())
        .select_from(AgentRun)
        .where(
            AgentRun.tenant_id == tenant_id,
            AgentRun.started_at >= since,
            AgentRun.status == "SUCCEEDED",
        )
    )
    failed = await session.scalar(
        select(func.count())
        .select_from(AgentRun)
        .where(
            AgentRun.tenant_id == tenant_id,
            AgentRun.started_at >= since,
            AgentRun.status.in_(("FAILED", "TIMED_OUT")),
        )
    )
    avg_ms = await session.scalar(
        select(func.avg(AgentRun.total_duration_ms)).where(
            AgentRun.tenant_id == tenant_id,
            AgentRun.started_at >= since,
            AgentRun.total_duration_ms.is_not(None),
        )
    )
    tool_count = await session.scalar(
        select(func.count())
        .select_from(ToolRun)
        .where(ToolRun.tenant_id == tenant_id, ToolRun.created_at >= since)
    )
    model_count = await session.scalar(
        select(func.count())
        .select_from(ModelCall)
        .where(ModelCall.tenant_id == tenant_id, ModelCall.started_at >= since)
    )
    token_row = (
        await session.execute(
            select(
                func.sum(ModelCall.input_tokens),
                func.sum(ModelCall.output_tokens),
                func.sum(ModelCall.estimated_cost),
                func.max(ModelCall.pricing_version),
                func.max(ModelCall.currency),
            ).where(ModelCall.tenant_id == tenant_id, ModelCall.started_at >= since)
        )
    ).one()
    cancelled = await session.scalar(
        select(func.count())
        .select_from(AgentRun)
        .where(
            AgentRun.tenant_id == tenant_id,
            AgentRun.started_at >= since,
            AgentRun.status == "CANCELLED",
        )
    )
    duration_count = await session.scalar(
        select(func.count())
        .select_from(AgentRun)
        .where(
            AgentRun.tenant_id == tenant_id,
            AgentRun.started_at >= since,
            AgentRun.total_duration_ms.is_not(None),
        )
    )
    duration_n = int(duration_count or 0)
    p50 = p95 = p99 = None
    if duration_n >= 2:
        p50 = await session.scalar(
            select(func.percentile_cont(0.50).within_group(AgentRun.total_duration_ms)).where(
                AgentRun.tenant_id == tenant_id,
                AgentRun.started_at >= since,
                AgentRun.total_duration_ms.is_not(None),
            )
        )
    if duration_n >= 20:
        p95 = await session.scalar(
            select(func.percentile_cont(0.95).within_group(AgentRun.total_duration_ms)).where(
                AgentRun.tenant_id == tenant_id,
                AgentRun.started_at >= since,
                AgentRun.total_duration_ms.is_not(None),
            )
        )
    if duration_n >= 100:
        p99 = await session.scalar(
            select(func.percentile_cont(0.99).within_group(AgentRun.total_duration_ms)).where(
                AgentRun.tenant_id == tenant_id,
                AgentRun.started_at >= since,
                AgentRun.total_duration_ms.is_not(None),
            )
        )
    stop = AgentRun.usage["stop_reason"].astext
    harness_rows = (
        await session.execute(
            select(
                func.count().filter(stop == "BUDGET_EXCEEDED"),
                func.count().filter(stop == "LOOP_DETECTED"),
                func.count().filter(stop == "RUN_TIMEOUT"),
                func.count().filter(stop == "MODEL_TIMEOUT"),
                func.count().filter(stop == "TOOL_TIMEOUT"),
                func.count().filter(stop == "CANCELLED"),
                func.count().filter(stop == "UNKNOWN_SIDE_EFFECT"),
                func.coalesce(func.sum(case((AgentRun.execution_attempt > 1, 1), else_=0)), 0),
            ).where(AgentRun.tenant_id == tenant_id, AgentRun.started_at >= since)
        )
    ).one()
    denied = await session.scalar(
        select(func.count())
        .select_from(ToolRun)
        .where(
            ToolRun.tenant_id == tenant_id,
            ToolRun.created_at >= since,
            ToolRun.error_code.in_(_PERMISSION_DENIED_CODES),
        )
    )
    total_n = int(total or 0)
    succeeded_n = int(succeeded or 0)
    failed_n = int(failed or 0)
    cancelled_n = int(cancelled or 0)
    model_n = int(model_count or 0)
    tool_n = int(tool_count or 0)
    return ok(
        {
            "tenant_id": tenant_id,
            "source_service": "copilot",
            "window_days": days,
            "denominator_note": "成功率分母为窗口内全部 AgentRun，含取消和未完成；运行成功不等于业务正确。",
            "agent_run_count": total_n,
            "agent_success_count": succeeded_n,
            "agent_failed_count": failed_n,
            "agent_cancelled_count": cancelled_n,
            "agent_success_rate": (succeeded_n / total_n) if total_n else None,
            "agent_failure_rate": (failed_n / total_n) if total_n else None,
            "agent_avg_duration_ms": float(avg_ms) if avg_ms is not None else None,
            "agent_p50_duration_ms": float(p50) if p50 is not None else None,
            "agent_p95_duration_ms": float(p95) if p95 is not None else None,
            "agent_p99_duration_ms": float(p99) if p99 is not None else None,
            "percentile_sample_size": duration_n,
            "first_token_latency_ms": None,
            "first_token_latency_status": "UNKNOWN",
            "avg_model_calls": (model_n / total_n) if total_n else None,
            "avg_tool_calls": (tool_n / total_n) if total_n else None,
            "tool_run_count": tool_n,
            "model_call_count": model_n,
            "input_tokens": int(token_row[0] or 0) if token_row[0] is not None else None,
            "output_tokens": int(token_row[1] or 0) if token_row[1] is not None else None,
            "estimated_cost": float(token_row[2]) if token_row[2] is not None else None,
            "pricing_version": token_row[3],
            "currency": token_row[4],
            "cost_basis": "copilot_model_calls.estimated_cost，按当时 pricing_version 估算，不是账单。",
            "harness_budget_exhausted": int(harness_rows[0] or 0),
            "harness_loop_detected": int(harness_rows[1] or 0),
            "harness_run_timeout": int(harness_rows[2] or 0),
            "harness_model_timeout": int(harness_rows[3] or 0),
            "harness_tool_timeout": int(harness_rows[4] or 0),
            "harness_user_cancelled": int(harness_rows[5] or 0),
            "harness_unknown_side_effect": int(harness_rows[6] or 0),
            "harness_recovery_attempts": int(harness_rows[7] or 0),
            "tool_policy_denied": int(denied or 0),
            "security_incident_count": None,
            "security_incident_note": "权限拒绝计入 tool_policy_denied，不自动记为安全事故。",
        }
    )


def _parse_updated_after(raw: str | None):
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


@router.get("/agent-runs")
async def export_agent_runs(
    session: ExportDb,
    tenant_id: ExportTenantId,
    cursor: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=200),
    updated_after: str | None = Query(default=None),
    id_after: int = Query(default=0, ge=0),
) -> ApiResponse[dict[str, Any]]:
    wm = func.coalesce(AgentRun.completed_at, AgentRun.heartbeat_at, AgentRun.started_at)
    since = _parse_updated_after(updated_after)
    stmt = select(AgentRun).where(AgentRun.tenant_id == tenant_id)
    if since is not None:
        stmt = stmt.where(or_(wm > since, and_(wm == since, AgentRun.id > id_after)))
    else:
        stmt = stmt.where(AgentRun.id > cursor)
    rows = list((await session.scalars(stmt.order_by(wm.asc(), AgentRun.id.asc()).limit(limit))).all())
    items = [
        {
            "source_record_id": str(row.id),
            "tenant_id": tenant_id,
            "event_type": "copilot.agent_run",
            "occurred_at": row.started_at.isoformat() if row.started_at else None,
            "source_updated_at": (row.completed_at or row.heartbeat_at or row.started_at).isoformat()
            if (row.completed_at or row.heartbeat_at or row.started_at)
            else None,
            "trace_id": row.request_id,
            "run_id": str(row.id),
            "span_id": f"agent:{row.id}",
            "operation_name": "agent.run",
            "payload": {
                "status": row.status,
                "graph_type": row.graph_type,
                "duration_ms": row.total_duration_ms,
                "error_code": row.error_code,
                "user_id": row.user_id,
                "conversation_id": row.conversation_id,
                "message_id": row.message_id,
                "business_task_id": row.business_task_id,
                "route_reason": row.route_reason,
                "request_id": row.request_id,
                "otel_trace_id": (row.usage or {}).get("otel_trace_id")
                if isinstance(row.usage, dict)
                else None,
                "first_token_ms": (row.usage or {}).get("first_token_ms")
                if isinstance(row.usage, dict)
                else None,
                "execution_source": (row.usage or {}).get("execution_source")
                if isinstance(row.usage, dict)
                else None,
                "stop_reason": (row.usage or {}).get("stop_reason") if isinstance(row.usage, dict) else None,
                "execution_attempt": row.execution_attempt,
                "attempt_id": row.execution_attempt,
                "model_calls": (row.usage or {}).get("model_calls") if isinstance(row.usage, dict) else None,
                "tool_calls": (row.usage or {}).get("tool_calls") if isinstance(row.usage, dict) else None,
                "failure_class": (
                    "PERMISSION_DENIED"
                    if row.error_code in _PERMISSION_DENIED_CODES
                    else "HARNESS_CONTROL"
                    if isinstance(row.usage, dict) and row.usage.get("stop_reason")
                    else "CANCELLED"
                    if row.status == "CANCELLED"
                    else "BUSINESS_FAILURE"
                    if row.status in {"FAILED", "TIMED_OUT"}
                    else "OK"
                ),
            },
        }
        for row in rows
    ]
    return ok(
        {
            "items": items,
            "next_cursor": rows[-1].id if rows else cursor,
            "has_more": len(rows) == limit,
        }
    )


@router.get("/tool-runs")
async def export_tool_runs(
    session: ExportDb,
    tenant_id: ExportTenantId,
    cursor: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=200),
    updated_after: str | None = Query(default=None),
    id_after: int = Query(default=0, ge=0),
) -> ApiResponse[dict[str, Any]]:
    wm = func.coalesce(ToolRun.completed_at, ToolRun.created_at)
    since = _parse_updated_after(updated_after)
    stmt = (
        select(ToolRun, Message.request_id)
        .join(Message, and_(Message.tenant_id == ToolRun.tenant_id, Message.id == ToolRun.message_id))
        .where(ToolRun.tenant_id == tenant_id)
    )
    if since is not None:
        stmt = stmt.where(or_(wm > since, and_(wm == since, ToolRun.id > id_after)))
    else:
        stmt = stmt.where(ToolRun.id > cursor)
    result = (await session.execute(stmt.order_by(wm.asc(), ToolRun.id.asc()).limit(limit))).all()
    items = []
    last_id = cursor
    for row, request_id in result:
        last_id = row.id
        items.append(
            {
                "source_record_id": str(row.id),
                "tenant_id": tenant_id,
                "event_type": "copilot.tool_run",
                "occurred_at": row.created_at.isoformat() if row.created_at else None,
                "source_updated_at": (row.completed_at or row.created_at).isoformat()
                if (row.completed_at or row.created_at)
                else None,
                "trace_id": request_id or None,
                "run_id": str(row.message_id),
                "span_id": row.tool_call_id,
                "operation_name": f"tool.{row.tool_name}",
                "payload": {
                    "tool_name": row.tool_name,
                    "status": row.status,
                    "duration_ms": row.duration_ms,
                    "error_code": row.error_code,
                    "permission_denied": row.error_code in _PERMISSION_DENIED_CODES,
                    "conversation_id": row.conversation_id,
                    "input_summary": (row.input_summary or "")[:200],
                    "output_summary": (row.output_summary or "")[:200],
                },
            }
        )
    return ok(
        {
            "items": items,
            "next_cursor": last_id,
            "has_more": len(items) == limit,
        }
    )


@router.get("/security-events")
async def export_security_events(
    session: ExportDb,
    tenant_id: ExportTenantId,
    cursor: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=200),
    stream: str = Query(default="all", pattern="^(all|audit|tool)$"),
) -> ApiResponse[dict[str, Any]]:
    """导出治理审计拒绝与工具权限拒绝。不含 Token / Prompt 原文。分流 cursor 避免漏扫。"""
    audits: list[AIGovernanceAudit] = []
    if stream in {"all", "audit"}:
        audits = list(
            (
                await session.scalars(
                    select(AIGovernanceAudit)
                    .where(AIGovernanceAudit.tenant_id == tenant_id, AIGovernanceAudit.id > cursor)
                    .order_by(AIGovernanceAudit.id.asc())
                    .limit(limit)
                )
            ).all()
        )
    items: list[dict[str, Any]] = []
    for row in audits:
        action = (row.action or "").upper()
        outcome = (row.outcome or "").upper()
        if "DENIED" not in action and outcome not in {"DENIED", "REJECTED", "FAILED"}:
            continue
        items.append(
            {
                "source_record_id": f"audit:{row.id}",
                "tenant_id": tenant_id,
                "event_type": "copilot.governance_audit",
                "occurred_at": row.created_at.isoformat() if row.created_at else None,
                "trace_id": row.request_id or None,
                "run_id": row.target_id,
                "risk_type": "PERMISSION_DENIED" if "DENIED" in action else "EXECUTION_ANOMALY",
                "severity": "HIGH" if "DENIED" in action else "MEDIUM",
                "payload": {
                    "action": row.action,
                    "outcome": row.outcome,
                    "target_type": row.target_type,
                    "actor_user_id": row.actor_user_id,
                    "safe_detail": row.safe_detail,
                },
            }
        )
    denied_tools: list[ToolRun] = []
    if stream in {"all", "tool"}:
        denied_tools = list(
            (
                await session.scalars(
                    select(ToolRun)
                    .where(
                        ToolRun.tenant_id == tenant_id,
                        ToolRun.error_code.in_(_PERMISSION_DENIED_CODES),
                        ToolRun.id > cursor,
                    )
                    .order_by(ToolRun.id.asc())
                    .limit(limit)
                )
            ).all()
        )
    for row in denied_tools:
        items.append(
            {
                "source_record_id": f"tool:{row.id}",
                "tenant_id": tenant_id,
                "event_type": "copilot.tool_denied",
                "occurred_at": row.created_at.isoformat() if row.created_at else None,
                "trace_id": None,
                "run_id": str(row.message_id),
                "span_id": row.tool_call_id,
                "risk_type": "PERMISSION_DENIED",
                "severity": "HIGH",
                "payload": {
                    "tool_name": row.tool_name,
                    "error_code": row.error_code,
                    "status": row.status,
                },
            }
        )
    next_ids = [row.id for row in audits] + [row.id for row in denied_tools]
    return ok(
        {
            "items": items,
            "next_cursor": max(next_ids) if next_ids else cursor,
            "has_more": len(audits) == limit or len(denied_tools) == limit,
        }
    )


@router.get("/skill-runs")
async def export_skill_runs(
    session: ExportDb,
    tenant_id: ExportTenantId,
    cursor: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=200),
    updated_after: str | None = Query(default=None),
    id_after: int = Query(default=0, ge=0),
) -> ApiResponse[dict[str, Any]]:
    wm = func.coalesce(SkillRun.finished_at, SkillRun.started_at, SkillRun.created_at)
    since = _parse_updated_after(updated_after)
    stmt = (
        select(SkillRun, Message.request_id)
        .outerjoin(
            Message,
            and_(Message.tenant_id == SkillRun.tenant_id, Message.id == SkillRun.message_id),
        )
        .where(SkillRun.tenant_id == tenant_id)
    )
    if since is not None:
        stmt = stmt.where(or_(wm > since, and_(wm == since, SkillRun.id > id_after)))
    else:
        stmt = stmt.where(SkillRun.id > cursor)
    result = (await session.execute(stmt.order_by(wm.asc(), SkillRun.id.asc()).limit(limit))).all()
    items = []
    last_id = cursor
    for row, request_id in result:
        last_id = row.id
        items.append(
            {
                "source_record_id": str(row.id),
                "tenant_id": tenant_id,
                "event_type": "copilot.skill_run",
                "occurred_at": (row.started_at or row.created_at).isoformat()
                if (row.started_at or row.created_at)
                else None,
                "trace_id": request_id or None,
                "run_id": str(row.message_id) if row.message_id else None,
                "span_id": f"skill:{row.id}",
                "operation_name": "skill.run",
                "payload": {
                    "status": row.status,
                    "skill_id": row.skill_id,
                    "skill_version": row.skill_version,
                    "selection_method": row.selection_method,
                    "conversation_id": row.conversation_id,
                    "safe_error": row.safe_error,
                },
            }
        )
    return ok({"items": items, "next_cursor": last_id, "has_more": len(items) == limit})


@router.get("/model-calls")
async def export_model_calls(
    session: ExportDb,
    tenant_id: ExportTenantId,
    cursor: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=200),
    updated_after: str | None = Query(default=None),
    id_after: int = Query(default=0, ge=0),
) -> ApiResponse[dict[str, Any]]:
    wm = func.coalesce(ModelCall.completed_at, ModelCall.started_at)
    since = _parse_updated_after(updated_after)
    stmt = select(ModelCall).where(ModelCall.tenant_id == tenant_id)
    if since is not None:
        stmt = stmt.where(or_(wm > since, and_(wm == since, ModelCall.id > id_after)))
    else:
        stmt = stmt.where(ModelCall.id > cursor)
    rows = list((await session.scalars(stmt.order_by(wm.asc(), ModelCall.id.asc()).limit(limit))).all())
    items = [
        {
            "source_record_id": str(row.id),
            "tenant_id": tenant_id,
            "event_type": "copilot.model_call",
            "occurred_at": row.started_at.isoformat() if row.started_at else None,
            "trace_id": row.request_id,
            "run_id": str(row.agent_run_id) if row.agent_run_id else None,
            "span_id": row.model_call_id,
            "parent_span_id": f"agent:{row.agent_run_id}" if row.agent_run_id else None,
            "operation_name": "model.call",
            "payload": {
                "status": row.status,
                "model_name": row.model_name,
                "model_provider": row.model_provider,
                "duration_ms": row.duration_ms,
                "input_tokens": row.input_tokens,
                "output_tokens": row.output_tokens,
                "estimated_cost": float(row.estimated_cost) if row.estimated_cost is not None else None,
                "currency": row.currency,
                "error_code": row.error_code,
            },
        }
        for row in rows
    ]
    return ok(
        {
            "items": items,
            "next_cursor": rows[-1].id if rows else cursor,
            "has_more": len(rows) == limit,
        }
    )


@router.get("/task-runs")
async def export_task_runs(
    session: ExportDb,
    tenant_id: ExportTenantId,
    cursor: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=200),
    updated_after: str | None = Query(default=None),
    id_after: int = Query(default=0, ge=0),
) -> ApiResponse[dict[str, Any]]:
    wm = func.coalesce(AgentTaskRun.completed_at, AgentTaskRun.started_at)
    since = _parse_updated_after(updated_after)
    stmt = (
        select(AgentTaskRun, AgentRun.request_id)
        .join(
            AgentRun,
            and_(AgentRun.tenant_id == AgentTaskRun.tenant_id, AgentRun.id == AgentTaskRun.agent_run_id),
        )
        .where(AgentTaskRun.tenant_id == tenant_id)
    )
    if since is not None:
        stmt = stmt.where(or_(wm > since, and_(wm == since, AgentTaskRun.id > id_after)))
    else:
        stmt = stmt.where(AgentTaskRun.id > cursor)
    result = (await session.execute(stmt.order_by(wm.asc(), AgentTaskRun.id.asc()).limit(limit))).all()
    items = []
    last_id = cursor
    for row, request_id in result:
        last_id = row.id
        items.append(
            {
                "source_record_id": str(row.id),
                "tenant_id": tenant_id,
                "event_type": "copilot.agent_task",
                "occurred_at": row.started_at.isoformat() if row.started_at else None,
                "trace_id": request_id,
                "run_id": str(row.agent_run_id),
                "span_id": f"task:{row.id}",
                "parent_span_id": f"agent:{row.agent_run_id}",
                "operation_name": f"agent.{row.agent_name}",
                "payload": {
                    "status": row.status,
                    "agent_name": row.agent_name,
                    "task_id": row.task_id,
                    "duration_ms": row.duration_ms,
                    "model_calls": row.model_calls,
                    "tool_calls": row.tool_calls,
                    "error_code": row.error_code,
                },
            }
        )
    return ok({"items": items, "next_cursor": last_id, "has_more": len(items) == limit})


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
    return ok(await AgentEvaluationService(session, _export_context(tenant_id)).list_datasets(page, page_size))


@router.post("/evaluation/datasets/{dataset_id}/cases")
async def add_evaluation_case(
    dataset_id: int,
    payload: EvaluationCaseCreate,
    session: ExportDb,
    tenant_id: ExportTenantId,
    actor_user_id: int = Query(default=0, ge=0),
) -> ApiResponse[Any]:
    """Platform 确认回归案例后写入本租户数据集。不复制到全局集。"""
    row = await AgentEvaluationService(session, _export_context(tenant_id, actor_user_id)).add_case(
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
    """冻结新版本。已有冻结版本不会被改写。"""
    row = await AgentEvaluationService(session, _export_context(tenant_id, actor_user_id)).freeze(
        dataset_id
    )
    return ok(row.model_dump(mode="json"), "已冻结数据集版本")


@router.get("/evaluation/datasets/{dataset_id}/versions")
async def export_dataset_versions(
    dataset_id: int,
    session: ExportDb,
    tenant_id: ExportTenantId,
) -> ApiResponse[Any]:
    versions = await AgentEvaluationService(session, _export_context(tenant_id)).versions(dataset_id)
    return ok([item.model_dump(mode="json") for item in versions])


@router.post("/evaluation/runs")
async def start_evaluation_run(
    payload: EvaluationRunCreate,
    session: ExportDb,
    tenant_id: ExportTenantId,
    actor_user_id: int = Query(default=0, ge=0),
) -> ApiResponse[Any]:
    context = _export_context(tenant_id, actor_user_id)
    row = await AgentEvaluationService(session, context).create_run(payload)
    await enqueue_evaluation(tenant_id, context.user_id, row.id)
    return ok(row.model_dump(mode="json"), "已排队评测")


@router.get("/evaluation/runs/{run_id}")
async def export_evaluation_run(
    run_id: int,
    session: ExportDb,
    tenant_id: ExportTenantId,
) -> ApiResponse[Any]:
    detail = await AgentEvaluationService(session, _export_context(tenant_id)).run_detail(run_id)
    return ok(detail.model_dump(mode="json"))


@router.get("/evaluation/runs/{run_id}/metrics")
async def export_evaluation_metrics(
    run_id: int,
    session: ExportDb,
    tenant_id: ExportTenantId,
) -> ApiResponse[Any]:
    return ok(await AgentEvaluationService(session, _export_context(tenant_id)).metrics(run_id))


@router.post("/evaluation/runs/{run_id}/cancel")
async def export_cancel_evaluation_run(
    run_id: int,
    session: ExportDb,
    tenant_id: ExportTenantId,
    actor_user_id: int = Query(default=0, ge=0),
) -> ApiResponse[Any]:
    row = await AgentEvaluationService(session, _export_context(tenant_id, actor_user_id)).cancel(run_id)
    return ok(row.model_dump(mode="json"), "已请求取消")


class JudgeIn(BaseModel):
    question: str
    answer: str
    expected: dict[str, Any] | None = None
    evidence: list[str] | None = None


@router.post("/evaluation/judge")
async def export_judge_answer(
    payload: JudgeIn,
    _: Annotated[None, Depends(_require_export_key)],
) -> ApiResponse[Any]:
    """Platform 裁判评估器调用 Copilot 已有模型。失败不得伪造分数。"""
    from app.evaluation.judge import judge_agent_answer

    judge, raw, error = await judge_agent_answer(
        question=payload.question,
        answer=payload.answer,
        expected=payload.expected,
        evidence=payload.evidence,
    )
    return ok({"judge": judge, "raw": raw, "error": error})


@router.post("/evaluation/datasets/{dataset_id}/cases/import-v24-regression")
async def import_v24_regression(
    dataset_id: int,
    session: ExportDb,
    tenant_id: ExportTenantId,
    actor_user_id: int = Query(default=0, ge=0),
) -> ApiResponse[Any]:
    return ok(
        await AgentEvaluationService(
            session, _export_context(tenant_id, actor_user_id)
        ).import_v24_regression_catalog(dataset_id)
    )


@router.post("/evaluation/datasets/{dataset_id}/cases/from-run")
async def export_case_from_run(
    dataset_id: int,
    payload: EvaluationCaseFromRunCreate,
    session: ExportDb,
    tenant_id: ExportTenantId,
    actor_user_id: int = Query(default=0, ge=0),
) -> ApiResponse[Any]:
    row = await AgentEvaluationService(
        session, _export_context(tenant_id, actor_user_id)
    ).add_case_from_agent_run(dataset_id, payload)
    return ok(row.model_dump(mode="json"), "已生成评测草稿")


@router.post("/evaluation/release-gate")
async def export_release_gate(
    payload: EvaluationReleaseGateCreate,
    session: ExportDb,
    tenant_id: ExportTenantId,
) -> ApiResponse[Any]:
    return ok(await AgentEvaluationService(session, _export_context(tenant_id)).release_gate(payload))
