"""安全风控：接入源事件、跑确定性规则、人工处置。不替代源服务 Guardrail。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from app.clients import copilot_client
from app.core.config import settings
from app.core.exceptions import AppError
from app.core.redaction import redact
from app.models.data import MetricSnapshot, RuntimeEvent, SyncCursor, SyncJob
from app.models.security import RiskAction, RiskAlert, RiskRule, SecurityEvent
from app.schemas.auth import PlatformPrincipal
from app.services.audit import AuditService
from app.services.cursors import decode_cursor, encode_cursor
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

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
        "threshold": {"count": 5, "window_minutes": 30},
        "description": "最近 Agent Run 连续失败达到阈值。",
        "detection_status": "IMPLEMENTED",
        "enabled": True,
    },
    {
        "code": "PERMISSION_DENIED",
        "name": "权限拒绝",
        "severity": "HIGH",
        "source_services": ["copilot"],
        "threshold": {"count": 5, "window_minutes": 10},
        "description": "接入 ToolPolicy / MCP / 工具 403 拒绝事件，并统计频率。",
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
        "description": "检测未脱敏的 Token/密钥形态。出现 [REDACTED] 不代表泄漏。",
        "detection_status": "IMPLEMENTED",
        "enabled": True,
    },
    {
        "code": "REPEATED_TOOL_CALL",
        "name": "工具异常重复调用",
        "severity": "MEDIUM",
        "source_services": ["copilot"],
        "threshold": {"count": 8, "window_minutes": 10},
        "description": "同一 Trace 内同一工具短时间重复调用。合法分页或列表查询不单独告警。",
        "detection_status": "IMPLEMENTED",
        "enabled": True,
    },
    {
        "code": "MODEL_FAILURE_RATE",
        "name": "模型调用失败率异常",
        "severity": "HIGH",
        "source_services": ["copilot"],
        "threshold": {"min_calls": 10, "failure_rate": 0.3, "window_minutes": 30},
        "description": "窗口内模型调用失败率超过阈值。",
        "detection_status": "IMPLEMENTED",
        "enabled": True,
    },
    {
        "code": "EXECUTION_LATENCY",
        "name": "执行耗时异常",
        "severity": "MEDIUM",
        "source_services": ["copilot", "knowledge"],
        "threshold": {"duration_ms": 60000, "count": 3, "window_minutes": 30},
        "description": "多次执行耗时超过阈值。",
        "detection_status": "IMPLEMENTED",
        "enabled": True,
    },
    {
        "code": "PERMISSION_DENIED_RATE",
        "name": "权限拒绝频率异常",
        "severity": "HIGH",
        "source_services": ["copilot"],
        "threshold": {"count": 8, "window_minutes": 15},
        "description": "窗口内权限拒绝次数超过阈值。",
        "detection_status": "IMPLEMENTED",
        "enabled": True,
    },
    {
        "code": "SYNC_LAG",
        "name": "数据同步异常",
        "severity": "MEDIUM",
        "source_services": ["erp", "knowledge", "copilot"],
        "threshold": {"lag_minutes": 60},
        "description": "同步任务失败或延迟超过阈值。",
        "detection_status": "IMPLEMENTED",
        "enabled": True,
    },
    {
        "code": "PROMPT_INJECTION",
        "name": "Prompt Injection（预留）",
        "severity": "HIGH",
        "source_services": ["copilot", "knowledge"],
        "threshold": {},
        "description": "不宣称已解决注入。继续复用源服务 ToolPolicy 与权限校验。",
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

_LIST_TOOLS = {"list_sales_orders", "list_documents", "keyword_search"}
_ALLOWED_TRANSITIONS = {
    "OPEN": {"IN_PROGRESS", "RESOLVED", "FALSE_POSITIVE"},
    "IN_PROGRESS": {"RESOLVED", "FALSE_POSITIVE", "OPEN"},
    "RESOLVED": {"OPEN"},
    "FALSE_POSITIVE": {"OPEN"},
}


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
            _validate_threshold(threshold)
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

    async def event_detail(self, event_id: int, tenant_ids: list[int]) -> dict[str, Any]:
        row = await self.get_event(event_id, tenant_ids)
        actions = list(
            (
                await self.session.scalars(
                    select(RiskAction)
                    .where(RiskAction.event_id == row.id)
                    .order_by(RiskAction.id.asc())
                )
            ).all()
        )
        alerts = list(
            (
                await self.session.scalars(
                    select(RiskAlert).where(RiskAlert.event_id == row.id).order_by(RiskAlert.id.desc())
                )
            ).all()
        )
        return {
            "event": row,
            "actions": actions,
            "alerts": alerts,
        }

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
        next_status = mapping[action]
        allowed = _ALLOWED_TRANSITIONS.get(row.status, set())
        if next_status not in allowed:
            raise AppError("不允许的状态流转", code=40072, status_code=400)
        row.status = next_status
        if next_status in {"RESOLVED", "FALSE_POSITIVE"}:
            row.recovered_at = datetime.now(UTC)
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

    async def list_alerts(
        self, tenant_ids: list[int], page: int, page_size: int, status: str | None = None
    ) -> tuple[list[RiskAlert], int]:
        stmt = select(RiskAlert).where(RiskAlert.tenant_id.in_(tenant_ids))
        count_stmt = select(func.count()).select_from(RiskAlert).where(RiskAlert.tenant_id.in_(tenant_ids))
        if status:
            stmt = stmt.where(RiskAlert.status == status)
            count_stmt = count_stmt.where(RiskAlert.status == status)
        total = int(await self.session.scalar(count_stmt) or 0)
        rows = list(
            (
                await self.session.scalars(
                    stmt.order_by(RiskAlert.id.desc()).offset((page - 1) * page_size).limit(page_size)
                )
            ).all()
        )
        return rows, total

    async def ingest_and_detect(self, tenant_ids: list[int]) -> int:
        """拉取 Copilot 安全事件并跑已实现规则。返回新建或更新事件数。"""
        created = 0
        for tenant_id in tenant_ids:
            created += await self._ingest_copilot(tenant_id)
            created += await self._run_rules(tenant_id)
        await self.session.commit()
        return created

    async def _ingest_copilot(self, tenant_id: int) -> int:
        created = 0
        for stream in ("audit", "tool"):
            stream_name = f"security_{stream}"
            cursor_row = await self.session.scalar(
                select(SyncCursor).where(
                    SyncCursor.source_service == "copilot",
                    SyncCursor.tenant_id == tenant_id,
                    SyncCursor.stream_name == stream_name,
                )
            )
            _ts, cursor = decode_cursor(cursor_row.cursor_value if cursor_row else "0")
            last_id = cursor
            pages = 0
            while pages < 20:
                page = await copilot_client.get(
                    "/api/v1/internal/platform/security-events",
                    tenant_id=tenant_id,
                    params={"cursor": last_id, "limit": 200, "stream": stream},
                )
                items = page.get("items") or []
                for item in items:
                    created += await self._upsert_event(
                        source_service="copilot",
                        source_event_id=str(item.get("source_record_id")),
                        tenant_id=tenant_id,
                        risk_type=item.get("risk_type") or "PERMISSION_DENIED",
                        severity=item.get("severity") or "HIGH",
                        occurred_at=_parse_dt(item.get("occurred_at")),
                        trace_id=item.get("trace_id"),
                        run_id=item.get("run_id") and str(item.get("run_id")),
                        detection_basis="源服务拒绝记录，不等于已确认安全事故",
                        payload=item.get("payload") or {},
                        rule_code="PERMISSION_DENIED",
                        actor_user_id=(item.get("payload") or {}).get("actor_user_id"),
                        fingerprint=_fingerprint(
                            "PERMISSION_DENIED",
                            tenant_id,
                            str(item.get("trace_id") or item.get("source_record_id")),
                        ),
                    )
                last_id = int(page.get("next_cursor") or last_id)
                pages += 1
                if not page.get("has_more") or not items:
                    break
            if cursor_row is None:
                cursor_row = SyncCursor(
                    source_service="copilot",
                    tenant_id=tenant_id,
                    stream_name=stream_name,
                    cursor_kind="id",
                )
                self.session.add(cursor_row)
            cursor_row.cursor_value = encode_cursor(record_id=last_id)
            cursor_row.last_item_count = pages
            cursor_row.updated_at = datetime.now(UTC)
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
            if rule.source_services and "copilot" not in rule.source_services and rule.code != "SYNC_LAG":
                if rule.source_services and not any(
                    item in {"copilot", "knowledge", "erp"} for item in rule.source_services
                ):
                    continue
            try:
                matched = 0
                if rule.code == "HIGH_TOOL_CALL_RATE":
                    matched = await self._detect_high_tool_rate(tenant_id, rule)
                elif rule.code == "CONSECUTIVE_FAILURES":
                    matched = await self._detect_consecutive_failures(tenant_id, rule)
                elif rule.code == "TOKEN_BUDGET_EXCEEDED":
                    matched = await self._detect_token_budget(tenant_id, rule)
                elif rule.code == "BASIC_SECRET_LEAK":
                    matched = await self._detect_secret_leak(tenant_id, rule)
                elif rule.code == "REPEATED_TOOL_CALL":
                    matched = await self._detect_repeated_tool(tenant_id, rule)
                elif rule.code == "MODEL_FAILURE_RATE":
                    matched = await self._detect_model_failure(tenant_id, rule)
                elif rule.code == "EXECUTION_LATENCY":
                    matched = await self._detect_latency(tenant_id, rule)
                elif rule.code == "PERMISSION_DENIED_RATE":
                    matched = await self._detect_denied_rate(tenant_id, rule)
                elif rule.code == "SYNC_LAG":
                    matched = await self._detect_sync_lag(tenant_id, rule)
                elif rule.code == "PERMISSION_DENIED":
                    matched = 0
                rule.last_run_at = datetime.now(UTC)
                rule.last_run_status = "SUCCESS"
                rule.last_match_count = matched
                created += matched
            except Exception:
                rule.last_run_at = datetime.now(UTC)
                rule.last_run_status = "FAILED"
                raise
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
        bucket = since.strftime("%Y%m%d%H")
        return await self._upsert_event(
            source_service="copilot",
            source_event_id=f"rule:HIGH_TOOL_CALL_RATE:{tenant_id}:{bucket}",
            tenant_id=tenant_id,
            risk_type="HIGH_TOOL_CALL_RATE",
            severity=rule.severity,
            occurred_at=datetime.now(UTC),
            detection_basis=f"{minutes} 分钟内工具调用 {count} 次，阈值 {limit}",
            payload={"count": count, "threshold": limit},
            rule_code=rule.code,
            fingerprint=_fingerprint(rule.code, tenant_id, bucket),
        )

    async def _detect_consecutive_failures(self, tenant_id: int, rule: RiskRule) -> int:
        limit = int((rule.threshold or {}).get("count") or 5)
        minutes = int((rule.threshold or {}).get("window_minutes") or 30)
        since = datetime.now(UTC) - timedelta(minutes=minutes)
        rows = list(
            (
                await self.session.scalars(
                    select(RuntimeEvent)
                    .where(
                        RuntimeEvent.tenant_id == tenant_id,
                        RuntimeEvent.event_type == "copilot.agent_run",
                        RuntimeEvent.occurred_at >= since,
                    )
                    .order_by(RuntimeEvent.occurred_at.desc())
                    .limit(limit)
                )
            ).all()
        )
        if len(rows) < limit:
            return 0
        statuses = [(row.status or (row.payload or {}).get("status")) for row in rows]
        if not all(status in {"FAILED", "TIMED_OUT"} for status in statuses):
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
            trace_id=rows[0].trace_id,
            fingerprint=_fingerprint(rule.code, tenant_id, rows[0].source_record_id),
        )

    async def _detect_token_budget(self, tenant_id: int, rule: RiskRule) -> int:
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
            fingerprint=_fingerprint(rule.code, tenant_id, str(row.id)),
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
            if "[REDACTED]" in blob and "sk-" not in blob.lower() and "bearer " not in blob.lower():
                continue
            if "sk-" in blob.lower() or "bearer eyj" in blob.lower():
                created += await self._upsert_event(
                    source_service=row.source_service,
                    source_event_id=f"rule:SECRET:{row.source_record_id}",
                    tenant_id=tenant_id,
                    risk_type="BASIC_SECRET_LEAK",
                    severity=rule.severity,
                    occurred_at=row.occurred_at,
                    trace_id=row.trace_id,
                    run_id=row.run_id,
                    detection_basis="载荷中出现未脱敏的密钥形态",
                    payload={"event_type": row.event_type},
                    rule_code=rule.code,
                    fingerprint=_fingerprint(rule.code, tenant_id, row.source_record_id),
                )
        return created

    async def _detect_repeated_tool(self, tenant_id: int, rule: RiskRule) -> int:
        minutes = int((rule.threshold or {}).get("window_minutes") or 10)
        limit = int((rule.threshold or {}).get("count") or 8)
        since = datetime.now(UTC) - timedelta(minutes=minutes)
        rows = list(
            (
                await self.session.scalars(
                    select(RuntimeEvent).where(
                        RuntimeEvent.tenant_id == tenant_id,
                        RuntimeEvent.event_type == "copilot.tool_run",
                        RuntimeEvent.occurred_at >= since,
                    )
                )
            ).all()
        )
        grouped: dict[tuple[str, str], int] = {}
        examples: dict[tuple[str, str], RuntimeEvent] = {}
        for row in rows:
            tool = str((row.payload or {}).get("tool_name") or "")
            if not tool or tool in _LIST_TOOLS:
                continue
            key = (row.trace_id or "none", tool)
            grouped[key] = grouped.get(key, 0) + 1
            examples[key] = row
        created = 0
        for (trace_id, tool), count in grouped.items():
            if count < limit:
                continue
            sample = examples[(trace_id, tool)]
            created += await self._upsert_event(
                source_service="copilot",
                source_event_id=f"rule:REPEATED_TOOL:{tenant_id}:{trace_id}:{tool}",
                tenant_id=tenant_id,
                risk_type="REPEATED_TOOL_CALL",
                severity=rule.severity,
                occurred_at=sample.occurred_at,
                trace_id=trace_id if trace_id != "none" else None,
                run_id=sample.run_id,
                detection_basis=f"Trace 内工具 {tool} 调用 {count} 次，阈值 {limit}",
                payload={"tool_name": tool, "count": count},
                rule_code=rule.code,
                fingerprint=_fingerprint(rule.code, tenant_id, f"{trace_id}:{tool}"),
            )
        return created

    async def _detect_model_failure(self, tenant_id: int, rule: RiskRule) -> int:
        minutes = int((rule.threshold or {}).get("window_minutes") or 30)
        min_calls = int((rule.threshold or {}).get("min_calls") or 10)
        rate_limit = float((rule.threshold or {}).get("failure_rate") or 0.3)
        since = datetime.now(UTC) - timedelta(minutes=minutes)
        rows = list(
            (
                await self.session.scalars(
                    select(RuntimeEvent).where(
                        RuntimeEvent.tenant_id == tenant_id,
                        RuntimeEvent.event_type == "copilot.model_call",
                        RuntimeEvent.occurred_at >= since,
                    )
                )
            ).all()
        )
        if len(rows) < min_calls:
            return 0
        failed = sum(
            1
            for row in rows
            if (row.status or (row.payload or {}).get("status")) in {"FAILED", "ERROR"}
        )
        rate = failed / len(rows)
        if rate < rate_limit:
            return 0
        bucket = since.strftime("%Y%m%d%H")
        return await self._upsert_event(
            source_service="copilot",
            source_event_id=f"rule:MODEL_FAILURE:{tenant_id}:{bucket}",
            tenant_id=tenant_id,
            risk_type="MODEL_FAILURE_RATE",
            severity=rule.severity,
            occurred_at=datetime.now(UTC),
            detection_basis=f"模型失败率 {rate:.2f}，样本 {len(rows)}",
            payload={"failure_rate": rate, "sample": len(rows)},
            rule_code=rule.code,
            fingerprint=_fingerprint(rule.code, tenant_id, bucket),
        )

    async def _detect_latency(self, tenant_id: int, rule: RiskRule) -> int:
        minutes = int((rule.threshold or {}).get("window_minutes") or 30)
        limit_ms = int((rule.threshold or {}).get("duration_ms") or 60000)
        count_limit = int((rule.threshold or {}).get("count") or 3)
        since = datetime.now(UTC) - timedelta(minutes=minutes)
        rows = list(
            (
                await self.session.scalars(
                    select(RuntimeEvent).where(
                        RuntimeEvent.tenant_id == tenant_id,
                        RuntimeEvent.event_type.in_(("copilot.agent_run", "knowledge.retrieval")),
                        RuntimeEvent.occurred_at >= since,
                    )
                )
            ).all()
        )
        slow = [
            row
            for row in rows
            if (row.duration_ms or (row.payload or {}).get("duration_ms") or (row.payload or {}).get("latency_ms") or 0)
            >= limit_ms
        ]
        if len(slow) < count_limit:
            return 0
        bucket = since.strftime("%Y%m%d%H")
        return await self._upsert_event(
            source_service=slow[0].source_service,
            source_event_id=f"rule:LATENCY:{tenant_id}:{bucket}",
            tenant_id=tenant_id,
            risk_type="EXECUTION_LATENCY",
            severity=rule.severity,
            occurred_at=datetime.now(UTC),
            trace_id=slow[0].trace_id,
            detection_basis=f"{len(slow)} 次执行超过 {limit_ms}ms",
            payload={"count": len(slow), "threshold_ms": limit_ms},
            rule_code=rule.code,
            fingerprint=_fingerprint(rule.code, tenant_id, bucket),
        )

    async def _detect_denied_rate(self, tenant_id: int, rule: RiskRule) -> int:
        minutes = int((rule.threshold or {}).get("window_minutes") or 15)
        limit = int((rule.threshold or {}).get("count") or 8)
        since = datetime.now(UTC) - timedelta(minutes=minutes)
        count = int(
            await self.session.scalar(
                select(func.count())
                .select_from(SecurityEvent)
                .where(
                    SecurityEvent.tenant_id == tenant_id,
                    SecurityEvent.risk_type == "PERMISSION_DENIED",
                    SecurityEvent.occurred_at >= since,
                )
            )
            or 0
        )
        if count < limit:
            return 0
        bucket = since.strftime("%Y%m%d%H")
        return await self._upsert_event(
            source_service="copilot",
            source_event_id=f"rule:DENIED_RATE:{tenant_id}:{bucket}",
            tenant_id=tenant_id,
            risk_type="PERMISSION_DENIED_RATE",
            severity=rule.severity,
            occurred_at=datetime.now(UTC),
            detection_basis=f"{minutes} 分钟内权限拒绝 {count} 次",
            payload={"count": count, "threshold": limit},
            rule_code=rule.code,
            fingerprint=_fingerprint(rule.code, tenant_id, bucket),
        )

    async def _detect_sync_lag(self, tenant_id: int, rule: RiskRule) -> int:
        lag_minutes = int((rule.threshold or {}).get("lag_minutes") or 60)
        job = await self.session.scalar(select(SyncJob).order_by(SyncJob.id.desc()).limit(1))
        if job is None:
            return 0
        stale = False
        reason = ""
        if job.status == "FAILED":
            stale = True
            reason = job.error_message or "最近同步失败"
        elif job.finished_at and (datetime.now(UTC) - job.finished_at) > timedelta(minutes=lag_minutes):
            stale = True
            reason = f"最近成功同步已超过 {lag_minutes} 分钟"
        if not stale:
            return 0
        return await self._upsert_event(
            source_service=job.source_service,
            source_event_id=f"rule:SYNC_LAG:{tenant_id}:{job.id}",
            tenant_id=tenant_id,
            risk_type="SYNC_LAG",
            severity=rule.severity,
            occurred_at=datetime.now(UTC),
            detection_basis=reason,
            payload={"job_id": job.id, "status": job.status},
            rule_code=rule.code,
            fingerprint=_fingerprint(rule.code, tenant_id, str(job.id)),
        )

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
        fingerprint: str | None = None,
    ) -> int:
        now = datetime.now(UTC)
        print_fp = fingerprint or _fingerprint(risk_type, tenant_id, source_event_id)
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
            ingested_at=now,
            payload=redact(payload),
            rule_code=rule_code,
            fingerprint=print_fp,
            occurrence_count=1,
            first_seen_at=occurred_at,
            last_seen_at=occurred_at,
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_platform_security_event",
            set_={
                "last_seen_at": now,
                "occurrence_count": SecurityEvent.occurrence_count + 1,
                "detection_basis": stmt.excluded.detection_basis,
                "payload": stmt.excluded.payload,
                "trace_id": stmt.excluded.trace_id,
                "run_id": stmt.excluded.run_id,
                "fingerprint": stmt.excluded.fingerprint,
            },
        )
        result = await self.session.execute(stmt)
        event = await self.session.scalar(
            select(SecurityEvent).where(
                SecurityEvent.source_service == source_service,
                SecurityEvent.source_event_id == source_event_id,
            )
        )
        if event is not None:
            await self._maybe_alert(event)
        return int(result.rowcount or 0)

    async def _maybe_alert(self, event: SecurityEvent) -> None:
        cooldown = timedelta(minutes=settings.alert_cooldown_minutes)
        if getattr(event, "traffic_kind", "PRODUCTION") == "SECURITY_EVAL":
            return
        if event.finding_kind == "TEST_FINDING":
            return
        if event.cooldown_until and event.cooldown_until > datetime.now(UTC):
            return
        if event.status in {"FALSE_POSITIVE"}:
            return
        window_start = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
        stmt = insert(RiskAlert).values(
            event_id=event.id,
            tenant_id=event.tenant_id,
            rule_code=event.rule_code or event.risk_type,
            fingerprint=event.fingerprint or event.source_event_id,
            severity=event.severity,
            status="OPEN",
            title=event.risk_type,
            message=event.detection_basis,
            window_start=window_start,
        )
        stmt = stmt.on_conflict_do_nothing(constraint="uq_platform_risk_alert_window")
        await self.session.execute(stmt)
        event.cooldown_until = datetime.now(UTC) + cooldown


def _fingerprint(rule: str, tenant_id: int, key: str) -> str:
    return f"{rule}:{tenant_id}:{key}"[:160]


def _validate_threshold(threshold: dict[str, Any]) -> None:
    for key, value in threshold.items():
        if isinstance(value, int | float) and value < 0:
            raise AppError("阈值必须为非负数", code=40073, status_code=400)


def _parse_dt(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str) and value:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    return datetime.now(UTC)
