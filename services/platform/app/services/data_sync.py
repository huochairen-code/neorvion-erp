"""数据中台同步。增量游标、幂等 upsert、部分失败记 PARTIAL。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients import copilot_client, erp_client, knowledge_client
from app.core.config import settings
from app.core.exceptions import AppError
from app.core.redaction import redact
from app.models.data import DataSource, MetricSnapshot, RuntimeEvent, SyncCursor, SyncJob
from app.schemas.auth import PlatformPrincipal
from app.services.audit import AuditService
from app.tasks.locks import acquire_lock, lock_key, release_lock

SOURCE_CLIENTS = {
    "erp": erp_client,
    "knowledge": knowledge_client,
    "copilot": copilot_client,
}


class DataSyncService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_sources(self) -> list[DataSource]:
        return list((await self.session.scalars(select(DataSource).order_by(DataSource.id))).all())

    async def list_jobs(self, page: int, page_size: int) -> tuple[list[SyncJob], int]:
        from sqlalchemy import func

        total = int(await self.session.scalar(select(func.count()).select_from(SyncJob)) or 0)
        rows = list(
            (
                await self.session.scalars(
                    select(SyncJob)
                    .order_by(SyncJob.id.desc())
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            ).all()
        )
        return rows, total

    async def enqueue_sync(
        self,
        principal: PlatformPrincipal,
        *,
        source_service: str,
        tenant_ids: list[int],
        trigger: str = "MANUAL",
    ) -> SyncJob:
        if source_service not in SOURCE_CLIENTS:
            raise AppError("未知数据源", code=40050, status_code=400)
        idempotency_key = f"{source_service}:{principal.user_id}:{uuid.uuid4().hex[:12]}"
        job = SyncJob(
            source_service=source_service,
            trigger=trigger,
            status="QUEUED",
            actor_user_id=principal.user_id,
            tenant_ids=tenant_ids,
            idempotency_key=idempotency_key,
        )
        self.session.add(job)
        await AuditService(self.session).write(
            principal,
            action="DATA_SYNC_REQUESTED",
            target_type="data_source",
            target_id=source_service,
            tenant_scope=tenant_ids,
        )
        await self.session.commit()
        await self.session.refresh(job)
        return job

    async def run_job(self, job_id: int) -> SyncJob:
        """执行一次同步。

        输入：已持久化的 job_id。
        输出：更新后的 SyncJob。
        设计：先把状态 CAS 成 RUNNING，再按租户拉取；单租户失败不影响其他租户。
        游标只在本页成功写入后前进，避免丢数据或重复计数。
        """
        token = uuid.uuid4().hex
        locked = await acquire_lock(lock_key("sync", job_id), token)
        if not locked:
            raise AppError("同步任务正在执行", code=40950, status_code=409)
        try:
            job = await self.session.get(SyncJob, job_id)
            if job is None:
                raise AppError("同步任务不存在", code=40450, status_code=404)
            if job.status not in {"QUEUED", "RUNNING"}:
                return job
            job.status = "RUNNING"
            job.started_at = datetime.now(UTC)
            await self.session.commit()
            stats = {
                "tenants": 0,
                "metrics_upserted": 0,
                "events_upserted": 0,
                "failed_tenants": [],
            }
            source = await self._source(job.source_service)
            for tenant_id in list(job.tenant_ids or []):
                try:
                    metric_n, event_n = await self._sync_tenant(job.source_service, tenant_id)
                    stats["tenants"] += 1
                    stats["metrics_upserted"] += metric_n
                    stats["events_upserted"] += event_n
                except AppError as exc:
                    stats["failed_tenants"].append({"tenant_id": tenant_id, "error": exc.message})
                except Exception as exc:  # noqa: BLE001
                    stats["failed_tenants"].append({"tenant_id": tenant_id, "error": str(exc)[:200]})
            job.stats = stats
            job.finished_at = datetime.now(UTC)
            if stats["failed_tenants"] and stats["tenants"] == 0:
                job.status = "FAILED"
                job.error_message = "全部租户同步失败"
                source.status = "DISCONNECTED"
                source.last_error = job.error_message
            elif stats["failed_tenants"]:
                job.status = "PARTIAL"
                job.error_message = f"{len(stats['failed_tenants'])} 个租户失败"
                source.status = "DEGRADED"
                source.last_error = job.error_message
            else:
                job.status = "SUCCESS"
                job.error_message = None
                source.status = "CONNECTED"
                source.last_error = None
            source.last_sync_at = job.finished_at
            source.last_sync_status = job.status
            await self.session.commit()
            await self.session.refresh(job)
            return job
        finally:
            await release_lock(lock_key("sync", job_id), token)

    async def _source(self, code: str) -> DataSource:
        row = await self.session.scalar(select(DataSource).where(DataSource.service_code == code))
        if row is None:
            raise AppError("数据源未配置", code=40451, status_code=404)
        return row

    async def _sync_tenant(self, source: str, tenant_id: int) -> tuple[int, int]:
        client = SOURCE_CLIENTS[source]
        window_end = datetime.now(UTC)
        window_start = window_end - timedelta(days=7)
        metrics = await client.get("/api/v1/internal/platform/metrics", tenant_id=tenant_id)
        metric_n = await self._upsert_metrics(source, tenant_id, metrics, window_start, window_end)
        event_n = 0
        if source == "copilot":
            event_n += await self._pull_events(
                client, source, tenant_id, "agent_runs", "/api/v1/internal/platform/agent-runs"
            )
            event_n += await self._pull_events(
                client, source, tenant_id, "tool_runs", "/api/v1/internal/platform/tool-runs"
            )
        elif source == "knowledge":
            event_n += await self._pull_events(
                client,
                source,
                tenant_id,
                "retrieval_logs",
                "/api/v1/internal/platform/retrieval-logs",
            )
        return metric_n, event_n

    async def _upsert_metrics(
        self,
        source: str,
        tenant_id: int,
        payload: dict[str, Any],
        window_start: datetime,
        window_end: datetime,
    ) -> int:
        specs = _metric_specs(source, payload)
        count = 0
        for spec in specs:
            stmt = insert(MetricSnapshot).values(
                source_service=source,
                tenant_id=tenant_id,
                metric_key=spec["key"],
                metric_value=spec["value"],
                currency=spec.get("currency"),
                unit=spec.get("unit"),
                window_start=window_start,
                window_end=window_end,
                captured_at=datetime.now(UTC),
                availability=spec["availability"],
                unavailable_reason=spec.get("reason"),
                source_payload=redact(spec.get("payload") or {}),
            )
            stmt = stmt.on_conflict_do_update(
                constraint="uq_platform_metric_snapshot",
                set_={
                    "metric_value": stmt.excluded.metric_value,
                    "currency": stmt.excluded.currency,
                    "unit": stmt.excluded.unit,
                    "captured_at": stmt.excluded.captured_at,
                    "availability": stmt.excluded.availability,
                    "unavailable_reason": stmt.excluded.unavailable_reason,
                    "source_payload": stmt.excluded.source_payload,
                },
            )
            await self.session.execute(stmt)
            count += 1
        await self.session.flush()
        return count

    async def _pull_events(
        self,
        client: Any,
        source: str,
        tenant_id: int,
        stream: str,
        path: str,
    ) -> int:
        cursor_row = await self.session.scalar(
            select(SyncCursor).where(
                SyncCursor.source_service == source,
                SyncCursor.tenant_id == tenant_id,
                SyncCursor.stream_name == stream,
            )
        )
        cursor = int(cursor_row.cursor_value) if cursor_row is not None else 0
        upserted = 0
        while True:
            page = await client.get(
                path,
                tenant_id=tenant_id,
                params={"cursor": cursor, "limit": settings.sync_page_size},
            )
            items = list(page.get("items") or [])
            for item in items:
                occurred = item.get("occurred_at") or datetime.now(UTC).isoformat()
                stmt = insert(RuntimeEvent).values(
                    source_service=source,
                    source_record_id=str(item.get("source_record_id")),
                    tenant_id=tenant_id,
                    event_type=item.get("event_type") or f"{source}.event",
                    occurred_at=datetime.fromisoformat(str(occurred).replace("Z", "+00:00")),
                    ingested_at=datetime.now(UTC),
                    trace_id=item.get("trace_id"),
                    run_id=item.get("run_id") and str(item.get("run_id")),
                    schema_version="v1",
                    payload=redact(item.get("payload") or {}),
                )
                stmt = stmt.on_conflict_do_nothing(constraint="uq_platform_runtime_event")
                result = await self.session.execute(stmt)
                upserted += result.rowcount or 0
            next_cursor = int(page.get("next_cursor") or cursor)
            cursor = next_cursor
            if cursor_row is None:
                cursor_row = SyncCursor(
                    source_service=source,
                    tenant_id=tenant_id,
                    stream_name=stream,
                    cursor_value=str(cursor),
                )
                self.session.add(cursor_row)
            else:
                cursor_row.cursor_value = str(cursor)
                cursor_row.updated_at = datetime.now(UTC)
            await self.session.flush()
            if not page.get("has_more") or not items:
                break
        return upserted


def _metric_specs(source: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
    if source == "erp":
        metrics = payload.get("metrics") or {}
        sales = metrics.get("sales") or {}
        after = metrics.get("after_sales") or {}
        inventory = metrics.get("inventory") or {}
        return [
            _num("erp.sales.order_count", sales.get("order_count"), "count"),
            _money(
                "erp.sales.gross_amount",
                sales.get("gross_sales_amount"),
                sales.get("currency_code") or sales.get("currency"),
            ),
            _num("erp.after_sale.count", after.get("after_sale_count"), "count"),
            _num("erp.inventory.total_quantity", inventory.get("total_quantity"), "qty"),
        ]
    if source == "knowledge":
        overview = payload.get("overview") or {}
        usage = payload.get("usage") or {}
        return [
            _num("knowledge.base_count", overview.get("knowledge_base_count"), "count"),
            _num("knowledge.document_count", overview.get("document_count"), "count"),
            _num("knowledge.query_count", usage.get("query_count"), "count"),
            _num("knowledge.latency_p50_ms", usage.get("latency_p50_ms"), "ms"),
            _num("knowledge.latency_p95_ms", usage.get("latency_p95_ms"), "ms"),
        ]
    if source == "copilot":
        return [
            _num("copilot.agent_run_count", payload.get("agent_run_count"), "count"),
            _num("copilot.agent_success_rate", payload.get("agent_success_rate"), "ratio"),
            _num("copilot.agent_failure_rate", payload.get("agent_failure_rate"), "ratio"),
            _num("copilot.agent_avg_duration_ms", payload.get("agent_avg_duration_ms"), "ms"),
            _num("copilot.tool_run_count", payload.get("tool_run_count"), "count"),
            _num("copilot.model_call_count", payload.get("model_call_count"), "count"),
            _num("copilot.input_tokens", payload.get("input_tokens"), "token"),
            _money(
                "copilot.estimated_cost",
                payload.get("estimated_cost"),
                payload.get("currency"),
                reason=payload.get("cost_basis"),
            ),
        ]
    return []


def _num(key: str, value: Any, unit: str) -> dict[str, Any]:
    if value is None:
        return {
            "key": key,
            "value": None,
            "unit": unit,
            "availability": "UNAVAILABLE",
            "reason": "源服务未返回该指标",
            "payload": {},
        }
    return {"key": key, "value": value, "unit": unit, "availability": "AVAILABLE", "payload": {}}


def _money(key: str, value: Any, currency: Any, reason: str | None = None) -> dict[str, Any]:
    spec = _num(key, value, "money")
    spec["currency"] = currency
    if reason:
        spec["payload"] = {"cost_basis": reason, "pricing_note": reason}
    return spec
