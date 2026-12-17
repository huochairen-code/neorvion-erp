"""安全风控：接入源事件、跑确定性规则、人工处置。不替代源服务 Guardrail。"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients import copilot_client
from app.core.exceptions import AppError
from app.core.redaction import redact
from app.models.data import RuntimeEvent
from app.models.security import RiskAction, RiskRule, SecurityEvent
from app.schemas.auth import PlatformPrincipal
from app.services.audit import AuditService

DEFAULT_RULES = [
    {
        "code": "HIGH_TOOL_CALL_RATE",
        "name": "高频工具调用",
        "severity": "MEDIUM",
        "source_services": ["copilot"],
        "threshold": {"count": 40, "window_minutes": 10},
        "description": "10 分钟内同一租户工具调用超过阈值。",
        "detection_status": "IMPLEMENTED",
        "enabled": True,
    },
    {
        "code": "CONSECUTIVE_FAILURES",
        "name": "连续执行失败",
        "severity": "HIGH",
        "source_services": ["copilot"],
        "threshold": {"count": 5},
        "description": "最近 Agent Run 连续失败达到阈值。",
        "detection_status": "IMPLEMENTED",
        "enabled": True,
    },
    {
        "code": "PERMISSION_DENIED",
        "name": "权限拒绝",
        "severity": "HIGH",
        "source_services": ["copilot"],
        "threshold": {},
        "description": "接入 ToolPolicy / MCP / 工具 403 拒绝事件。",
        "detection_status": "IMPLEMENTED",
        "enabled": True,
    },
    {
        "code": "TOKEN_BUDGET_EXCEEDED",
        "name": "Token 消耗超阈值",
        "severity": "MEDIUM",
        "source_services": ["copilot"],
        "threshold": {"input_tokens": 200000},
        "description": "同步窗口内 input_tokens 超过配置阈值。",
        "detection_status": "IMPLEMENTED",
        "enabled": True,
    },
    {
        "code": "BASIC_SECRET_LEAK",
        "name": "基础敏感信息检测",
        "severity": "HIGH",
        "source_services": ["copilot", "knowledge"],
        "threshold": {},
        "description": "对已脱敏载荷做 Token/密钥形态检测，不是完整 DLP。",
        "detection_status": "IMPLEMENTED",
        "enabled": True,
    },
    {
        "code": "PROMPT_INJECTION",
        "name": "Prompt Injection（预留）",
        "severity": "HIGH",
        "source_services": ["copilot", "knowledge"],
        "threshold": {},
        "description": "V1 不宣称已解决注入。继续复用源服务 ToolPolicy 与权限校验。",
        "detection_status": "RESERVED",
        "enabled": False,
    },
    {
        "code": "CROSS_TENANT_ACCESS",
        "name": "跨租户访问（预留）",
        "severity": "CRITICAL",
        "source_services": ["erp", "knowledge", "copilot"],
        "threshold": {},
        "description": "实时阻断仍在 IAM / 源服务，Platform 只做事后记录。",
        "detection_status": "RESERVED",
        "enabled": False,
    },
]


class SecurityHubService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_rules(self) -> list[RiskRule]:
        return list((await self.session.scalars(select(RiskRule).order_by(RiskRule.id))).all())

    async def patch_rule(
        self,
        principal: PlatformPrincipal,
        rule_id: int,
        *,
        enabled: bool | None = None,
        severity: str | None = None,
        threshold: dict[str, Any] | None = None,
    ) -> RiskRule:
        rule = await self.session.get(RiskRule, rule_id)
        if rule is None:
            raise AppError("规则不存在", code=40470, status_code=404)
        if rule.detection_status == "RESERVED" and enabled:
            raise AppError("预留规则不能启用为已实现检测", code=40070, status_code=400)
        if enabled is not None:
            rule.enabled = enabled
        if severity:
            rule.severity = severity
        if threshold is not None:
            rule.threshold = threshold
        rule.updated_at = datetime.now(UTC)
        await AuditService(self.session).write(
            principal,
            action="RISK_RULE_UPDATED",
            target_type="risk_rule",
            target_id=rule.code,
            detail={"enabled": rule.enabled, "severity": rule.severity, "threshold": rule.threshold},
        )
        await self.session.commit()
        await self.session.refresh(rule)
        return rule

    async def list_events(
        self,
        tenant_ids: list[int],
        *,
        status: str | None = None,
        risk_type: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[SecurityEvent], int]:
        stmt = select(SecurityEvent).where(SecurityEvent.tenant_id.in_(tenant_ids))
        count_stmt = select(func.count()).select_from(SecurityEvent).where(
            SecurityEvent.tenant_id.in_(tenant_ids)
        )
        if status:
            stmt = stmt.where(SecurityEvent.status == status)
            count_stmt = count_stmt.where(SecurityEvent.status == status)
        if risk_type:
            stmt = stmt.where(SecurityEvent.risk_type == risk_type)
            count_stmt = count_stmt.where(SecurityEvent.risk_type == risk_type)
        total = int(await self.session.scalar(count_stmt) or 0)
        rows = list(
            (
                await self.session.scalars(
                    stmt.order_by(SecurityEvent.id.desc())
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            ).all()
        )
        return rows, total

    async def get_event(self, event_id: int, tenant_ids: list[int]) -> SecurityEvent:
        row = await self.session.get(SecurityEvent, event_id)
        if row is None or row.tenant_id not in tenant_ids:
            raise AppError("安全事件不存在或不可访问", code=40471, status_code=404)
        return row

    async def handle_event(
        self,
        principal: PlatformPrincipal,
        event_id: int,
        tenant_ids: list[int],
        *,
        action: str,
        comment: str | None,
    ) -> SecurityEvent:
        row = await self.get_event(event_id, tenant_ids)
        mapping = {
            "IN_PROGRESS": "IN_PROGRESS",
            "RESOLVE": "RESOLVED",
            "FALSE_POSITIVE": "FALSE_POSITIVE",
        }
        if action not in mapping:
            raise AppError("不支持的处置动作", code=40071, status_code=400)
        row.status = mapping[action]
        self.session.add(
            RiskAction(
                event_id=row.id,
                actor_user_id=principal.user_id,
                action=action,
                comment=comment,
            )
        )
        await AuditService(self.session).write(
            principal,
            action=f"SECURITY_{action}",
            target_type="security_event",
            target_id=str(row.id),
            tenant_scope=[row.tenant_id],
            detail={"comment": comment},
        )
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def ingest_and_detect(self, tenant_ids: list[int]) -> int:
        """拉取 Copilot 安全事件并跑已实现规则。返回新建事件数。"""
        created = 0
        for tenant_id in tenant_ids:
            created += await self._ingest_copilot(tenant_id)
            created += await self._run_rules(tenant_id)
        await self.session.commit()
        return created

    async def _ingest_copilot(self, tenant_id: int) -> int:
        page = await copilot_client.get(
            "/api/v1/internal/platform/security-events",
            tenant_id=tenant_id,
            params={"cursor": 0, "limit": 200},
        )
        created = 0
        for item in page.get("items") or []:
            created += await self._upsert_event(
                source_service="copilot",
                source_event_id=str(item.get("source_record_id")),
                tenant_id=tenant_id,
                risk_type=item.get("risk_type") or "PERMISSION_DENIED",
                severity=item.get("severity") or "HIGH",
                occurred_at=_parse_dt(item.get("occurred_at")),
                trace_id=item.get("trace_id"),
                run_id=item.get("run_id") and str(item.get("run_id")),
                detection_basis="源服务拒绝记录",
                payload=item.get("payload") or {},
                rule_code="PERMISSION_DENIED",
                actor_user_id=(item.get("payload") or {}).get("actor_user_id"),
            )
        return created

    async def _run_rules(self, tenant_id: int) -> int:
        rules = [
            row
            for row in await self.list_rules()
            if row.enabled and row.detection_status == "IMPLEMENTED"
        ]
        created = 0
        for rule in rules:
            if rule.tenant_scope and tenant_id not in rule.tenant_scope:
                continue
            if rule.code == "HIGH_TOOL_CALL_RATE":
                created += await self._detect_high_tool_rate(tenant_id, rule)
            elif rule.code == "CONSECUTIVE_FAILURES":
                created += await self._detect_consecutive_failures(tenant_id, rule)
            elif rule.code == "TOKEN_BUDGET_EXCEEDED":
                created += await self._detect_token_budget(tenant_id, rule)
            elif rule.code == "BASIC_SECRET_LEAK":
                created += await self._detect_secret_leak(tenant_id, rule)
        return created

    async def _detect_high_tool_rate(self, tenant_id: int, rule: RiskRule) -> int:
        minutes = int((rule.threshold or {}).get("window_minutes") or 10)
        limit = int((rule.threshold or {}).get("count") or 40)
        since = datetime.now(UTC) - timedelta(minutes=minutes)
        count = int(
            await self.session.scalar(
                select(func.count())
                .select_from(RuntimeEvent)
                .where(
                    RuntimeEvent.tenant_id == tenant_id,
                    RuntimeEvent.event_type == "copilot.tool_run",
                    RuntimeEvent.occurred_at >= since,
                )
            )
            or 0
        )
        if count < limit:
            return 0
        return await self._upsert_event(
            source_service="copilot",
            source_event_id=f"rule:HIGH_TOOL_CALL_RATE:{tenant_id}:{since.strftime('%Y%m%d%H%M')}",
            tenant_id=tenant_id,
            risk_type="HIGH_TOOL_CALL_RATE",
            severity=rule.severity,
            occurred_at=datetime.now(UTC),
            detection_basis=f"{minutes} 分钟内工具调用 {count} 次，阈值 {limit}",
            payload={"count": count, "threshold": limit},
            rule_code=rule.code,
        )

    async def _detect_consecutive_failures(self, tenant_id: int, rule: RiskRule) -> int:
        limit = int((rule.threshold or {}).get("count") or 5)
        rows = list(
            (
                await self.session.scalars(
                    select(RuntimeEvent)
                    .where(
                        RuntimeEvent.tenant_id == tenant_id,
                        RuntimeEvent.event_type == "copilot.agent_run",
                    )
                    .order_by(RuntimeEvent.occurred_at.desc())
                    .limit(limit)
                )
            ).all()
        )
        if len(rows) < limit:
            return 0
        if not all((row.payload or {}).get("status") in {"FAILED", "TIMED_OUT"} for row in rows):
            return 0
        latest = rows[0].occurred_at
        return await self._upsert_event(
            source_service="copilot",
            source_event_id=f"rule:CONSECUTIVE_FAILURES:{tenant_id}:{rows[0].source_record_id}",
            tenant_id=tenant_id,
            risk_type="CONSECUTIVE_FAILURES",
            severity=rule.severity,
            occurred_at=latest,
            detection_basis=f"最近 {limit} 次 Agent Run 全部失败",
            payload={"run_ids": [row.run_id for row in rows]},
            rule_code=rule.code,
        )

    async def _detect_token_budget(self, tenant_id: int, rule: RiskRule) -> int:
        from app.models.data import MetricSnapshot

        threshold = int((rule.threshold or {}).get("input_tokens") or 200000)
        row = await self.session.scalar(
            select(MetricSnapshot)
            .where(
                MetricSnapshot.tenant_id == tenant_id,
                MetricSnapshot.metric_key == "copilot.input_tokens",
            )
            .order_by(MetricSnapshot.captured_at.desc())
            .limit(1)
        )
        if row is None or row.metric_value is None or float(row.metric_value) < threshold:
            return 0
        return await self._upsert_event(
            source_service="copilot",
            source_event_id=f"rule:TOKEN_BUDGET:{tenant_id}:{row.id}",
            tenant_id=tenant_id,
            risk_type="TOKEN_BUDGET_EXCEEDED",
            severity=rule.severity,
            occurred_at=row.captured_at,
            detection_basis=f"input_tokens={row.metric_value} 超过 {threshold}",
            payload={"input_tokens": float(row.metric_value), "threshold": threshold},
            rule_code=rule.code,
        )

    async def _detect_secret_leak(self, tenant_id: int, rule: RiskRule) -> int:
        rows = list(
            (
                await self.session.scalars(
                    select(RuntimeEvent)
                    .where(RuntimeEvent.tenant_id == tenant_id)
                    .order_by(RuntimeEvent.id.desc())
                    .limit(50)
                )
            ).all()
        )
        created = 0
        for row in rows:
            blob = str(row.payload)
            if "[REDACTED]" in blob:
                created += await self._upsert_event(
                    source_service=row.source_service,
                    source_event_id=f"rule:SECRET:{row.source_record_id}",
                    tenant_id=tenant_id,
                    risk_type="BASIC_SECRET_LEAK",
                    severity=rule.severity,
                    occurred_at=row.occurred_at,
                    trace_id=row.trace_id,
                    run_id=row.run_id,
                    detection_basis="载荷中出现已脱敏秘密形态，仅提示存在敏感字段",
                    payload={"event_type": row.event_type},
                    rule_code=rule.code,
                )
        return created

    async def _upsert_event(
        self,
        *,
        source_service: str,
        source_event_id: str,
        tenant_id: int,
        risk_type: str,
        severity: str,
        occurred_at: datetime,
        detection_basis: str,
        payload: dict[str, Any],
        rule_code: str | None = None,
        trace_id: str | None = None,
        run_id: str | None = None,
        actor_user_id: int | None = None,
    ) -> int:
        stmt = insert(SecurityEvent).values(
            source_service=source_service,
            source_event_id=source_event_id,
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            risk_type=risk_type,
            severity=severity,
            trace_id=trace_id,
            run_id=run_id,
            detection_basis=detection_basis,
            status="OPEN",
            occurred_at=occurred_at,
            ingested_at=datetime.now(UTC),
            payload=redact(payload),
            rule_code=rule_code,
        )
        stmt = stmt.on_conflict_do_nothing(constraint="uq_platform_security_event")
        result = await self.session.execute(stmt)
        return int(result.rowcount or 0)


def _parse_dt(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str) and value:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    return datetime.now(UTC)
