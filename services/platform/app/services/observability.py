"""由 RuntimeEvent 重建 Trace/Span。明确标记为 RECONSTRUCTED，不是源服务 OTel 采集。"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.redaction import redact, strip_io
from app.models.data import RuntimeEvent
from app.models.observability import PlatformSpan, PlatformTrace
from app.models.security import SecurityEvent


class ObservabilityService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def rebuild_tenant(self, source: str, tenant_id: int) -> int:
        """把该租户最近同步的运行事件重建为执行视图。"""
        since = datetime.now(UTC) - timedelta(days=min(7, settings.trace_retention_days))
        rows = list(
            (
                await self.session.scalars(
                    select(RuntimeEvent).where(
                        RuntimeEvent.source_service == source,
                        RuntimeEvent.tenant_id == tenant_id,
                        RuntimeEvent.occurred_at >= since,
                        RuntimeEvent.trace_id.is_not(None),
                    )
                )
            ).all()
        )
        grouped: dict[str, list[RuntimeEvent]] = defaultdict(list)
        for row in rows:
            if row.trace_id:
                grouped[row.trace_id].append(row)
        for trace_id, events in grouped.items():
            await self._upsert_trace(source, tenant_id, trace_id, events)
        await self.session.flush()
        return len(grouped)

    async def list_traces(
        self,
        tenant_ids: list[int],
        *,
        source_service: str | None = None,
        status: str | None = None,
        trace_id: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[PlatformTrace], int]:
        stmt = select(PlatformTrace).where(PlatformTrace.tenant_id.in_(tenant_ids))
        count_stmt = select(func.count()).select_from(PlatformTrace).where(
            PlatformTrace.tenant_id.in_(tenant_ids)
        )
        if source_service:
            stmt = stmt.where(PlatformTrace.source_service == source_service)
            count_stmt = count_stmt.where(PlatformTrace.source_service == source_service)
        if status:
            stmt = stmt.where(PlatformTrace.status == status)
            count_stmt = count_stmt.where(PlatformTrace.status == status)
        if trace_id:
            stmt = stmt.where(PlatformTrace.trace_id == trace_id)
            count_stmt = count_stmt.where(PlatformTrace.trace_id == trace_id)
        total = int(await self.session.scalar(count_stmt) or 0)
        rows = list(
            (
                await self.session.scalars(
                    stmt.order_by(PlatformTrace.started_at.desc().nullslast())
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            ).all()
        )
        return rows, total

    async def get_trace(
        self,
        tenant_ids: list[int],
        *,
        source_service: str,
        tenant_id: int,
        trace_id: str,
        include_io: bool,
    ) -> dict[str, Any]:
        row = await self.session.scalar(
            select(PlatformTrace).where(
                PlatformTrace.source_service == source_service,
                PlatformTrace.tenant_id == tenant_id,
                PlatformTrace.trace_id == trace_id,
            )
        )
        if row is None or row.tenant_id not in tenant_ids:
            raise AppError("执行链路不存在或不可访问", code=40480, status_code=404)
        spans = list(
            (
                await self.session.scalars(
                    select(PlatformSpan)
                    .where(
                        PlatformSpan.source_service == source_service,
                        PlatformSpan.tenant_id == tenant_id,
                        PlatformSpan.trace_id == trace_id,
                    )
                    .order_by(PlatformSpan.start_time.asc().nullslast(), PlatformSpan.id.asc())
                )
            ).all()
        )
        events, _ = await self._related_events(tenant_ids, trace_id)
        security = list(
            (
                await self.session.scalars(
                    select(SecurityEvent).where(
                        SecurityEvent.tenant_id == tenant_id,
                        SecurityEvent.trace_id == trace_id,
                    )
                )
            ).all()
        )
        span_out = []
        for span in spans:
            item = _span_dict(span)
            if not include_io:
                item["io_preview"] = strip_io(item.get("io_preview") or {})
            span_out.append(item)
        durations = [item["duration_ms"] for item in span_out if item.get("duration_ms") is not None]
        slowest = max(span_out, key=lambda item: item.get("duration_ms") or -1, default=None)
        errors = [item for item in span_out if str(item.get("status") or "").upper() in {"FAILED", "ERROR", "TIMED_OUT"}]
        return {
            "view_kind": row.view_kind,
            "note": "本链路由 Copilot/Knowledge 业务运行记录重建，不是独立采集的 OpenTelemetry Trace。",
            "trace": _trace_dict(row),
            "spans": span_out,
            "tree": _span_tree(span_out),
            "slowest_span": slowest,
            "error_spans": errors,
            "related_events": events,
            "related_security_events": [
                {
                    "id": item.id,
                    "risk_type": item.risk_type,
                    "severity": item.severity,
                    "status": item.status,
                    "detection_basis": item.detection_basis,
                }
                for item in security
            ],
            "duration_sum_ms": sum(durations) if durations else None,
        }

    async def performance(
        self,
        tenant_ids: list[int],
        *,
        hours: int = 24,
    ) -> dict[str, Any]:
        since = datetime.now(UTC) - timedelta(hours=hours)
        rows = list(
            (
                await self.session.scalars(
                    select(PlatformTrace).where(
                        PlatformTrace.tenant_id.in_(tenant_ids),
                        PlatformTrace.started_at >= since,
                    )
                )
            ).all()
        )
        if not rows:
            return {
                "sample_size": 0,
                "window_hours": hours,
                "request_count": None,
                "success_rate": None,
                "failure_rate": None,
                "p50_ms": None,
                "p95_ms": None,
                "model_call_count": None,
                "tool_call_count": None,
                "token_usage": None,
                "estimated_cost": None,
                "note": "选定时间范围内没有重建后的执行视图。缺失值不是 0。",
            }
        durations = sorted(int(row.duration_ms) for row in rows if row.duration_ms is not None)
        success = sum(1 for row in rows if row.status in {"SUCCEEDED", "SUCCESS", "COMPLETED"})
        failed = sum(1 for row in rows if row.status in {"FAILED", "TIMED_OUT", "ERROR"})
        tokens = [int(row.token_usage) for row in rows if row.token_usage is not None]
        costs = [float(row.estimated_cost) for row in rows if row.estimated_cost is not None]
        span_rows = list(
            (
                await self.session.scalars(
                    select(PlatformSpan).where(
                        PlatformSpan.tenant_id.in_(tenant_ids),
                        PlatformSpan.start_time >= since,
                    )
                )
            ).all()
        )
        model_n = sum(1 for row in span_rows if row.event_type.endswith("model_call") or row.model_name)
        tool_n = sum(1 for row in span_rows if row.event_type.endswith("tool_run") or row.tool_name)
        return {
            "sample_size": len(rows),
            "window_hours": hours,
            "request_count": len(rows),
            "success_rate": (success / len(rows)) if rows else None,
            "failure_rate": (failed / len(rows)) if rows else None,
            "p50_ms": _percentile(durations, 50),
            "p95_ms": _percentile(durations, 95),
            "model_call_count": model_n if span_rows else None,
            "tool_call_count": tool_n if span_rows else None,
            "token_usage": sum(tokens) if tokens else None,
            "estimated_cost": sum(costs) if costs else None,
            "cost_basis": "源服务 model_calls.estimated_cost 估算，不是账单。",
            "harness_budget_exhausted": sum(
                1 for row in rows if (row.error_type or "") == "BUDGET_EXCEEDED" or (row.status or "") == "BUDGET_EXCEEDED"
            ),
            "cancelled_count": sum(1 for row in rows if row.status in {"CANCELLED"}),
            "note": "统计样本为 Platform 已重建的 Trace，时间范围为最近窗口。运行成功不等于业务正确。P95 在样本不足时可能来自源指标而非本页。",
        }

    async def _related_events(self, tenant_ids: list[int], trace_id: str) -> tuple[list[dict[str, Any]], int]:
        rows = list(
            (
                await self.session.scalars(
                    select(RuntimeEvent)
                    .where(RuntimeEvent.tenant_id.in_(tenant_ids), RuntimeEvent.trace_id == trace_id)
                    .order_by(RuntimeEvent.occurred_at.asc())
                )
            ).all()
        )
        return (
            [
                {
                    "id": row.id,
                    "event_type": row.event_type,
                    "run_id": row.run_id,
                    "status": row.status,
                    "occurred_at": row.occurred_at.isoformat() if row.occurred_at else None,
                }
                for row in rows
            ],
            len(rows),
        )

    async def _upsert_trace(
        self,
        source: str,
        tenant_id: int,
        trace_id: str,
        events: list[RuntimeEvent],
    ) -> None:
        events = sorted(events, key=lambda item: item.occurred_at)
        root = next((item for item in events if item.event_type.endswith("agent_run")), events[0])
        ended = max((item.occurred_at for item in events), default=root.occurred_at)
        duration = root.duration_ms
        if duration is None and root.occurred_at and ended:
            duration = int((ended - root.occurred_at).total_seconds() * 1000)
        payload = root.payload or {}
        tokens = _sum_int(events, "input_tokens") + _sum_int(events, "output_tokens")
        cost = _sum_float(events, "estimated_cost")
        status = str(payload.get("status") or root.status or "UNKNOWN")
        error = payload.get("error_code") or payload.get("error_message")
        error_type = str(payload.get("stop_reason") or payload.get("failure_class") or payload.get("error_code") or "") or None
        stmt = insert(PlatformTrace).values(
            tenant_id=tenant_id,
            source_service=source,
            trace_id=trace_id,
            view_kind="RECONSTRUCTED",
            run_id=root.run_id,
            conversation_id=root.conversation_id or str(payload.get("conversation_id") or "") or None,
            task_id=str(payload.get("business_task_id") or "") or None,
            operation_name=root.operation_name or root.event_type,
            status=status,
            error_type=error_type,
            error_message=str(error)[:300] if error else None,
            started_at=root.occurred_at,
            ended_at=ended,
            duration_ms=duration,
            model_name=_first_str(events, "model_name"),
            token_usage=tokens or None,
            estimated_cost=cost,
            cost_currency=_first_str(events, "currency"),
            attributes=redact(
                {
                    "graph_type": payload.get("graph_type"),
                    "route_reason": payload.get("route_reason"),
                    "execution_source": payload.get("execution_source"),
                    "stop_reason": payload.get("stop_reason"),
                    "failure_class": payload.get("failure_class"),
                    "attempt_id": payload.get("attempt_id") or payload.get("execution_attempt"),
                    "event_count": len(events),
                }
            ),
            updated_at=datetime.now(UTC),
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_platform_trace",
            set_={
                "status": stmt.excluded.status,
                "run_id": stmt.excluded.run_id,
                "ended_at": stmt.excluded.ended_at,
                "duration_ms": stmt.excluded.duration_ms,
                "error_type": stmt.excluded.error_type,
                "error_message": stmt.excluded.error_message,
                "token_usage": stmt.excluded.token_usage,
                "estimated_cost": stmt.excluded.estimated_cost,
                "attributes": stmt.excluded.attributes,
                "updated_at": stmt.excluded.updated_at,
            },
        )
        await self.session.execute(stmt)
        root_span_id = _span_id_for(root)
        for event in events:
            payload = event.payload or {}
            span_id = event.span_id or _span_id_for(event)
            parent = event.parent_span_id
            if parent is None and event is not root:
                parent = root_span_id
            has_io = any(key in payload for key in ("query_preview", "input_summary", "output_summary", "strategy"))
            io_preview = redact(
                {
                    key: payload.get(key)
                    for key in ("query_preview", "strategy", "tool_name", "model_name", "selection_method")
                    if payload.get(key) is not None
                },
                max_len=settings.trace_io_max_chars,
            )
            span_stmt = insert(PlatformSpan).values(
                tenant_id=tenant_id,
                source_service=source,
                trace_id=trace_id,
                span_id=span_id,
                parent_span_id=parent,
                operation_name=event.operation_name or event.event_type,
                event_type=event.event_type,
                status=str(payload.get("status") or event.status or "UNKNOWN"),
                error_type=str(payload.get("error_code") or "") or None,
                error_message=str(payload.get("safe_error") or payload.get("error_message") or "")[:300] or None,
                start_time=event.occurred_at,
                end_time=event.source_updated_at or event.occurred_at,
                duration_ms=event.duration_ms or payload.get("duration_ms") or payload.get("latency_ms"),
                model_name=payload.get("model_name"),
                tool_name=payload.get("tool_name"),
                token_usage=_int_or_none(payload.get("input_tokens")) if payload.get("input_tokens") is not None else None,
                estimated_cost=payload.get("estimated_cost"),
                has_io=has_io,
                attributes=redact(
                    {
                        "source_record_id": event.source_record_id,
                        "run_id": event.run_id,
                        "graph_type": payload.get("graph_type"),
                        "rerank_applied": payload.get("rerank_applied"),
                    }
                ),
                io_preview=io_preview,
            )
            span_stmt = span_stmt.on_conflict_do_update(
                constraint="uq_platform_span",
                set_={
                    "status": span_stmt.excluded.status,
                    "duration_ms": span_stmt.excluded.duration_ms,
                    "error_type": span_stmt.excluded.error_type,
                    "error_message": span_stmt.excluded.error_message,
                    "end_time": span_stmt.excluded.end_time,
                    "token_usage": span_stmt.excluded.token_usage,
                    "estimated_cost": span_stmt.excluded.estimated_cost,
                    "attributes": span_stmt.excluded.attributes,
                    "io_preview": span_stmt.excluded.io_preview,
                    "has_io": span_stmt.excluded.has_io,
                },
            )
            await self.session.execute(span_stmt)


def _span_id_for(event: RuntimeEvent) -> str:
    if event.span_id:
        return event.span_id
    return f"{event.event_type}:{event.source_record_id}"


def _sum_int(events: list[RuntimeEvent], key: str) -> int:
    total = 0
    for event in events:
        value = (event.payload or {}).get(key)
        if isinstance(value, int | float):
            total += int(value)
    return total


def _sum_float(events: list[RuntimeEvent], key: str) -> float | None:
    values = []
    for event in events:
        value = (event.payload or {}).get(key)
        if isinstance(value, int | float):
            values.append(float(value))
    return sum(values) if values else None


def _first_str(events: list[RuntimeEvent], key: str) -> str | None:
    for event in events:
        value = (event.payload or {}).get(key)
        if value:
            return str(value)
    return None


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, int | float):
        return int(value)
    return None


def _percentile(sorted_values: list[int], pct: int) -> int | None:
    if not sorted_values:
        return None
    index = min(len(sorted_values) - 1, max(0, int(round((pct / 100) * (len(sorted_values) - 1)))))
    return sorted_values[index]


def _trace_dict(row: PlatformTrace) -> dict[str, Any]:
    return {
        "tenant_id": row.tenant_id,
        "source_service": row.source_service,
        "trace_id": row.trace_id,
        "view_kind": row.view_kind,
        "run_id": row.run_id,
        "conversation_id": row.conversation_id,
        "task_id": row.task_id,
        "operation_name": row.operation_name,
        "status": row.status,
        "error_type": row.error_type,
        "error_message": row.error_message,
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "ended_at": row.ended_at.isoformat() if row.ended_at else None,
        "duration_ms": row.duration_ms,
        "model_name": row.model_name,
        "token_usage": row.token_usage,
        "estimated_cost": float(row.estimated_cost) if row.estimated_cost is not None else None,
        "cost_currency": row.cost_currency,
        "attributes": row.attributes,
    }


def _span_dict(row: PlatformSpan) -> dict[str, Any]:
    return {
        "span_id": row.span_id,
        "parent_span_id": row.parent_span_id,
        "operation_name": row.operation_name,
        "event_type": row.event_type,
        "status": row.status,
        "error_type": row.error_type,
        "error_message": row.error_message,
        "start_time": row.start_time.isoformat() if row.start_time else None,
        "end_time": row.end_time.isoformat() if row.end_time else None,
        "duration_ms": row.duration_ms,
        "model_name": row.model_name,
        "tool_name": row.tool_name,
        "token_usage": row.token_usage,
        "estimated_cost": float(row.estimated_cost) if row.estimated_cost is not None else None,
        "has_io": row.has_io,
        "attributes": row.attributes,
        "io_preview": row.io_preview,
    }


def _span_tree(spans: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_parent: dict[str | None, list[dict[str, Any]]] = defaultdict(list)
    ids = {item["span_id"] for item in spans}
    for item in spans:
        parent = item.get("parent_span_id")
        if parent not in ids:
            parent = None
        by_parent[parent].append(item)

    def build(parent: str | None) -> list[dict[str, Any]]:
        nodes = []
        for item in by_parent.get(parent, []):
            nodes.append({**item, "children": build(item["span_id"])})
        return nodes

    return build(None)
