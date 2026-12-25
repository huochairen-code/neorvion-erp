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
from app.services.cursors import decode_cursor, encode_cursor
from app.services.observability import ObservabilityService
from app.tasks.claim import claim_sync_job, heartbeat_sync, worker_id
from app.tasks.locks import acquire_lock, lock_key, release_lock, stream_lock_key

SOURCE_CLIENTS = {
    "erp": erp_client,
    "knowledge": knowledge_client,
    "copilot": copilot_client,
}

COPILOT_STREAMS = (
    ("agent_runs", "/api/v1/internal/platform/agent-runs", True),
    ("tool_runs", "/api/v1/internal/platform/tool-runs", True),
    ("skill_runs", "/api/v1/internal/platform/skill-runs", True),
    ("model_calls", "/api/v1/internal/platform/model-calls", True),
    ("task_runs", "/api/v1/internal/platform/task-runs", True),
    ("feedbacks", "/api/v1/internal/platform/feedbacks", True),
)
KNOWLEDGE_STREAMS = (
    ("retrieval_logs", "/api/v1/internal/platform/retrieval-logs", True),
    ("feedbacks", "/api/v1/internal/platform/feedbacks", True),
)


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

    async def get_job(self, job_id: int) -> SyncJob:
        job = await self.session.get(SyncJob, job_id)
        if job is None:
            raise AppError("同步任务不存在", code=40450, status_code=404)
        return job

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

    async def enqueue_scheduled_sync(self, *, source_service: str, tenant_ids: list[int]) -> SyncJob | None:
        """定时采集。Copilot 执行不依赖这次同步。已有同小时任务则跳过。"""
        if not tenant_ids or source_service not in SOURCE_CLIENTS:
            return None
        hour_key = datetime.now(UTC).strftime("%Y%m%d%H")
        idempotency_key = f"scheduled:{source_service}:{hour_key}"
        existing = await self.session.scalar(
            select(SyncJob).where(SyncJob.idempotency_key == idempotency_key)
        )
        if existing is not None:
            return existing
        running = await self.session.scalar(
            select(SyncJob.id).where(
                SyncJob.source_service == source_service,
                SyncJob.trigger == "SCHEDULED",
                SyncJob.status.in_({"QUEUED", "RUNNING"}),
            )
        )
        if running is not None:
            return None
        job = SyncJob(
            source_service=source_service,
            trigger="SCHEDULED",
            status="QUEUED",
            actor_user_id=0,
            tenant_ids=tenant_ids,
            idempotency_key=idempotency_key,
        )
        self.session.add(job)
        await self.session.commit()
        await self.session.refresh(job)
        return job

    async def retry_job(self, principal: PlatformPrincipal, job_id: int) -> SyncJob:
        old = await self.get_job(job_id)
        if old.status not in {"FAILED", "PARTIAL"}:
            raise AppError("只有失败或部分成功的任务可以重试", code=40052, status_code=400)
        return await self.enqueue_sync(
            principal,
            source_service=old.source_service,
            tenant_ids=list(old.tenant_ids or []),
            trigger="RETRY",
        )

    async def run_job(self, job_id: int) -> SyncJob:
        """执行一次同步。

        输入：已持久化的 job_id。
        输出：更新后的 SyncJob。
        设计：PostgreSQL CAS 领取 RUNNING，再按租户提交；单租户失败不影响其他租户。
        游标只在本页成功写入后前进，避免丢数据。
        """
        owner = worker_id()
        token = uuid.uuid4().hex
        locked = await acquire_lock(lock_key("sync", job_id), token)
        if not locked:
            job = await self.session.get(SyncJob, job_id)
            if job is None:
                raise AppError("同步任务不存在", code=40450, status_code=404)
            return job
        try:
            claimed = await claim_sync_job(self.session, job_id, owner=owner)
            await self.session.commit()
            if claimed is None:
                job = await self.session.get(SyncJob, job_id)
                if job is None:
                    raise AppError("同步任务不存在", code=40450, status_code=404)
                return job
            job = claimed
            stats: dict[str, Any] = {
                "tenants": 0,
                "metrics_upserted": 0,
                "events_upserted": 0,
                "events_updated": 0,
                "failed_tenants": [],
            }
            source = await self._source(job.source_service)
            now = datetime.now(UTC)
            if job.timeout_at and now > job.timeout_at:
                job.status = "FAILED"
                job.error_message = "同步超时"
                job.finished_at = now
                source.status = "DEGRADED"
                source.last_error = job.error_message
                source.last_sync_status = job.status
                await self.session.commit()
                return job
            for tenant_id in list(job.tenant_ids or []):
                try:
                    await heartbeat_sync(self.session, job.id, owner=owner)
                    metric_n, event_n = await self._sync_tenant(job.source_service, tenant_id)
                    stats["tenants"] += 1
                    stats["metrics_upserted"] += metric_n
                    stats["events_upserted"] += event_n
                    await self.session.commit()
                except AppError as exc:
                    await self.session.rollback()
                    stats["failed_tenants"].append({"tenant_id": tenant_id, "error": exc.message})
                    job = await self.session.get(SyncJob, job_id) or job
                    source = await self._source(job.source_service)
                except Exception as exc:  # noqa: BLE001
                    await self.session.rollback()
                    stats["failed_tenants"].append({"tenant_id": tenant_id, "error": str(exc)[:200]})
                    job = await self.session.get(SyncJob, job_id) or job
                    source = await self._source(job.source_service)
            job.stats = stats
            job.finished_at = datetime.now(UTC)
            job.lease_until = None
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

    async def health(self, tenant_ids: list[int]) -> dict[str, Any]:
        sources = await self.list_sources()
        cursors = list(
            (
                await self.session.scalars(
                    select(SyncCursor).where(SyncCursor.tenant_id.in_(tenant_ids or [0])).order_by(
                        SyncCursor.source_service, SyncCursor.stream_name
                    )
                )
            ).all()
        )
        latest_jobs = list(
            (await self.session.scalars(select(SyncJob).order_by(SyncJob.id.desc()).limit(10))).all()
        )
        return {
            "sources": [
                {
                    "service_code": row.service_code,
                    "status": row.status,
                    "last_sync_at": row.last_sync_at.isoformat() if row.last_sync_at else None,
                    "last_sync_status": row.last_sync_status,
                    "last_error": row.last_error,
                }
                for row in sources
            ],
            "cursors": [
                {
                    "source_service": row.source_service,
                    "tenant_id": row.tenant_id,
                    "stream_name": row.stream_name,
                    "cursor_value": row.cursor_value,
                    "lag_seconds": row.lag_seconds,
                    "last_item_count": row.last_item_count,
                    "updated_at": row.updated_at.isoformat() if row.updated_at else None,
                }
                for row in cursors
            ],
            "recent_jobs": [
                {
                    "id": row.id,
                    "source_service": row.source_service,
                    "status": row.status,
                    "stats": row.stats,
                    "error_message": row.error_message,
                    "finished_at": row.finished_at.isoformat() if row.finished_at else None,
                }
                for row in latest_jobs
            ],
        }

    async def _source(self, code: str) -> DataSource:
        row = await self.session.scalar(select(DataSource).where(DataSource.service_code == code))
        if row is None:
            raise AppError("数据源未配置", code=40451, status_code=404)
        return row

    async def _sync_tenant(self, source: str, tenant_id: int) -> tuple[int, int]:
        client = SOURCE_CLIENTS[source]
        window_end = datetime.now(UTC)
        window_start = window_end.replace(microsecond=0) - timedelta(days=7)
        metrics = await client.get("/api/v1/internal/platform/metrics", tenant_id=tenant_id)
        metric_n = await self._upsert_metrics(source, tenant_id, metrics, window_start, window_end)
        event_n = 0
        streams = COPILOT_STREAMS if source == "copilot" else KNOWLEDGE_STREAMS if source == "knowledge" else ()
        for stream, path, use_updated in streams:
            event_n += await self._pull_events(
                client, source, tenant_id, stream, path, use_updated_at=use_updated
            )
        if streams:
            await ObservabilityService(self.session).rebuild_tenant(source, tenant_id)
        if source in {"copilot", "knowledge"}:
            from app.services.governance_data import GovernanceDataService

            await GovernanceDataService(self.session).ingest_synced_feedbacks(source, tenant_id)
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
                captured_at=window_end,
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
        *,
        use_updated_at: bool,
    ) -> int:
        lock_token = uuid.uuid4().hex
        stream_key = stream_lock_key(source, tenant_id, stream)
        if not await acquire_lock(stream_key, lock_token, ttl=settings.job_lease_seconds):
            return 0
        try:
            cursor_row = await self.session.scalar(
                select(SyncCursor).where(
                    SyncCursor.source_service == source,
                    SyncCursor.tenant_id == tenant_id,
                    SyncCursor.stream_name == stream,
                )
            )
            updated_at, record_id = decode_cursor(cursor_row.cursor_value if cursor_row else "0")
            if use_updated_at and updated_at is not None:
                overlap = timedelta(seconds=int(cursor_row.overlap_seconds if cursor_row else settings.sync_overlap_seconds))
                updated_at = updated_at - overlap
            upserted = 0
            last_updated = updated_at
            last_id = record_id
            while True:
                params: dict[str, Any] = {"cursor": last_id, "limit": settings.sync_page_size}
                if use_updated_at and updated_at is not None:
                    params["updated_after"] = updated_at.isoformat()
                    params["id_after"] = last_id
                page = await client.get(path, tenant_id=tenant_id, params=params)
                items = list(page.get("items") or [])
                page_last_updated = last_updated
                page_last_id = last_id
                for item in items:
                    occurred = item.get("occurred_at") or datetime.now(UTC).isoformat()
                    source_updated = item.get("source_updated_at") or occurred
                    parsed_occurred = _parse_dt(occurred)
                    parsed_updated = _parse_dt(source_updated)
                    payload = redact(item.get("payload") or {}, max_len=settings.trace_io_max_chars)
                    stmt = insert(RuntimeEvent).values(
                        source_service=source,
                        source_record_id=str(item.get("source_record_id")),
                        tenant_id=tenant_id,
                        event_type=item.get("event_type") or f"{source}.event",
                        occurred_at=parsed_occurred,
                        ingested_at=datetime.now(UTC),
                        trace_id=item.get("trace_id"),
                        run_id=item.get("run_id") and str(item.get("run_id")),
                        schema_version="v2",
                        conversation_id=str((payload or {}).get("conversation_id") or "") or None,
                        operation_name=item.get("operation_name") or (payload or {}).get("operation_name"),
                        duration_ms=payload.get("duration_ms") if isinstance(payload, dict) else None,
                        status=str(payload.get("status") or "") or None if isinstance(payload, dict) else None,
                        span_id=item.get("span_id"),
                        parent_span_id=item.get("parent_span_id"),
                        source_updated_at=parsed_updated,
                        payload=payload,
                    )
                    stmt = stmt.on_conflict_do_update(
                        constraint="uq_platform_runtime_event",
                        set_={
                            "occurred_at": stmt.excluded.occurred_at,
                            "trace_id": stmt.excluded.trace_id,
                            "run_id": stmt.excluded.run_id,
                            "payload": stmt.excluded.payload,
                            "status": stmt.excluded.status,
                            "duration_ms": stmt.excluded.duration_ms,
                            "source_updated_at": stmt.excluded.source_updated_at,
                            "span_id": stmt.excluded.span_id,
                            "parent_span_id": stmt.excluded.parent_span_id,
                            "operation_name": stmt.excluded.operation_name,
                            "conversation_id": stmt.excluded.conversation_id,
                        },
                    )
                    await self.session.execute(stmt)
                    upserted += 1
                    page_last_id = int(item.get("source_record_id") or page_last_id)
                    page_last_updated = parsed_updated
                next_cursor = int(page.get("next_cursor") or page_last_id)
                if items:
                    last_id = next_cursor
                    last_updated = page_last_updated
                    encoded = encode_cursor(record_id=last_id, updated_at=last_updated if use_updated_at else None)
                    now = datetime.now(UTC)
                    lag = None
                    if last_updated is not None:
                        lag = max(0, int((now - last_updated).total_seconds()))
                    if cursor_row is None:
                        cursor_row = SyncCursor(
                            source_service=source,
                            tenant_id=tenant_id,
                            stream_name=stream,
                            cursor_value=encoded,
                            cursor_kind="updated_at_id" if use_updated_at else "id",
                            last_source_updated_at=last_updated,
                            last_item_count=len(items),
                            lag_seconds=lag,
                            overlap_seconds=settings.sync_overlap_seconds,
                            updated_at=now,
                        )
                        self.session.add(cursor_row)
                    else:
                        cursor_row.cursor_value = encoded
                        cursor_row.cursor_kind = "updated_at_id" if use_updated_at else "id"
                        cursor_row.last_source_updated_at = last_updated
                        cursor_row.last_item_count = len(items)
                        cursor_row.lag_seconds = lag
                        cursor_row.updated_at = now
                    await self.session.flush()
                if not page.get("has_more") or not items:
                    break
            return upserted
        finally:
            await release_lock(stream_key, lock_token)


def _parse_dt(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str) and value:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    return datetime.now(UTC)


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
            _num("copilot.agent_cancelled_count", payload.get("agent_cancelled_count"), "count"),
            _num("copilot.agent_avg_duration_ms", payload.get("agent_avg_duration_ms"), "ms"),
            _num("copilot.agent_p50_duration_ms", payload.get("agent_p50_duration_ms"), "ms"),
            _num("copilot.agent_p95_duration_ms", payload.get("agent_p95_duration_ms"), "ms"),
            _num("copilot.agent_p99_duration_ms", payload.get("agent_p99_duration_ms"), "ms"),
            _num("copilot.tool_run_count", payload.get("tool_run_count"), "count"),
            _num("copilot.model_call_count", payload.get("model_call_count"), "count"),
            _num("copilot.input_tokens", payload.get("input_tokens"), "token"),
            _num("copilot.output_tokens", payload.get("output_tokens"), "token"),
            _num("copilot.harness_budget_exhausted", payload.get("harness_budget_exhausted"), "count"),
            _num("copilot.harness_loop_detected", payload.get("harness_loop_detected"), "count"),
            _num("copilot.harness_run_timeout", payload.get("harness_run_timeout"), "count"),
            _num("copilot.harness_tool_timeout", payload.get("harness_tool_timeout"), "count"),
            _num("copilot.tool_policy_denied", payload.get("tool_policy_denied"), "count"),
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
