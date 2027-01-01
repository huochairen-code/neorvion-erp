"""后台任务。最终状态写 PostgreSQL。Redis 只做锁和可选队列。

调度器负责发现到期评测计划。
Worker 负责领取并执行任务。
评测执行器仍在 Copilot / Knowledge。
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime

from sqlalchemy import or_, select, update

from app.core.config import settings
from app.db.session import SessionLocal
from app.models.data import SyncJob
from app.models.evaluation import EvalJob
from app.models.governance_data import SampleCleanJob
from app.services.data_sync import DataSyncService
from app.services.eval_plans import EvalPlanService
from app.services.evaluation import EvaluationHubService
from app.services.governance_data import GovernanceDataService
from app.services.reports import GovernanceReportService
from app.tasks.locks import acquire_lock, lock_key, release_lock

logger = logging.getLogger(__name__)
_tasks: set[asyncio.Task] = set()
_inflight: set[tuple[str, int]] = set()


def _spawn(coro) -> None:
    task = asyncio.create_task(coro)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def schedule_sync(job_id: int) -> None:
    key = ("sync", job_id)
    if key in _inflight:
        return
    _inflight.add(key)

    async def _wrapped() -> None:
        try:
            await _run_sync(job_id)
        finally:
            _inflight.discard(key)

    _spawn(_wrapped())


async def schedule_eval(job_id: int) -> None:
    key = ("eval", job_id)
    if key in _inflight:
        return
    _inflight.add(key)

    async def _wrapped() -> None:
        try:
            await _run_eval(job_id)
        finally:
            _inflight.discard(key)

    _spawn(_wrapped())


async def _run_sync(job_id: int) -> None:
    try:
        async with SessionLocal() as session:
            await DataSyncService(session).run_job(job_id)
    except Exception:
        logger.exception("sync job failed job_id=%s", job_id)


async def _run_eval(job_id: int) -> None:
    try:
        async with SessionLocal() as session:
            await EvaluationHubService(session).execute_job(job_id)
    except Exception:
        logger.exception("eval job failed job_id=%s", job_id)


async def schedule_clean(job_id: int) -> None:
    key = ("clean", job_id)
    if key in _inflight:
        return
    _inflight.add(key)

    async def _wrapped() -> None:
        try:
            await _run_clean(job_id)
        finally:
            _inflight.discard(key)

    _spawn(_wrapped())


async def _run_clean(job_id: int) -> None:
    try:
        async with SessionLocal() as session:
            await GovernanceDataService(session).execute_clean_job(job_id)
    except Exception:
        logger.exception("clean job failed job_id=%s", job_id)


async def recover_loop() -> None:
    """服务重启后从数据库捞出 QUEUED 或租约过期的 RUNNING 任务。"""
    while True:
        try:
            now = datetime.now(UTC)
            async with SessionLocal() as session:
                await _expire_exhausted(session, now)
                sync_ids = list(
                    (
                        await session.scalars(
                            select(SyncJob.id).where(
                                or_(
                                    SyncJob.status == "QUEUED",
                                    (SyncJob.status == "RUNNING")
                                    & ((SyncJob.lease_until.is_(None)) | (SyncJob.lease_until < now)),
                                )
                            )
                        )
                    ).all()
                )
                eval_ids = list(
                    (
                        await session.scalars(
                            select(EvalJob.id).where(
                                EvalJob.status.in_({"QUEUED", "RUNNING"}),
                                or_(
                                    EvalJob.status == "QUEUED",
                                    (EvalJob.lease_until.is_(None)) | (EvalJob.lease_until < now),
                                ),
                            )
                        )
                    ).all()
                )
                try:
                    clean_ids = list(
                        (
                            await session.scalars(
                                select(SampleCleanJob.id).where(
                                    SampleCleanJob.status == "QUEUED",
                                )
                            )
                        ).all()
                    )
                except Exception:
                    await session.rollback()
                    clean_ids = []
                try:
                    from app.services.model_gateway import recover_model_reservations

                    await recover_model_reservations(session)
                except Exception:
                    logger.exception("model budget reservation recover failed")
            for job_id in sync_ids:
                await schedule_sync(job_id)
            for job_id in eval_ids:
                await schedule_eval(job_id)
            for job_id in clean_ids:
                await schedule_clean(job_id)
        except Exception:
            logger.exception("platform recover loop failed")
        await asyncio.sleep(max(10, settings.worker_poll_seconds * 10))


async def scheduler_loop() -> None:
    """轻量调度器：到期计划入队、每日报告。多实例靠 Redis 锁 + 任务唯一键。"""
    while True:
        token = "scheduler"
        if await acquire_lock(lock_key("scheduler", "tick"), token, ttl=settings.scheduler_lock_seconds):
            try:
                async with SessionLocal() as session:
                    job_ids = await EvalPlanService(session).dispatch_due()
                for job_id in job_ids:
                    await schedule_eval(job_id)
                if settings.scheduled_sync_enabled:
                    await _maybe_scheduled_sync()
                if settings.scheduled_security_scan_enabled:
                    await _maybe_security_scan()
                if settings.report_daily_enabled:
                    await _maybe_daily_report()
            except Exception:
                logger.exception("platform scheduler loop failed")
            finally:
                await release_lock(lock_key("scheduler", "tick"), token)
        await asyncio.sleep(settings.scheduler_poll_seconds)


async def _scheduled_tenant_ids() -> list[int]:
    """优先用已同步过的租户；没有游标时再问 IAM。失败则跳过，不阻塞 Copilot。"""
    async with SessionLocal() as session:
        from app.models.data import SyncCursor

        known = list((await session.scalars(select(SyncCursor.tenant_id).distinct())).all())
    ids = sorted({int(item) for item in known if item})
    if ids:
        return ids
    try:
        from app.services.scope import ScopeService

        tenants = await ScopeService().list_tenants()
        return [item.id for item in tenants if item.status == "ACTIVE"]
    except Exception:
        logger.warning("scheduled tenant discovery failed", exc_info=True)
        return []


async def _maybe_scheduled_sync() -> None:
    tenant_ids = await _scheduled_tenant_ids()
    if not tenant_ids:
        return
    async with SessionLocal() as session:
        service = DataSyncService(session)
        jobs = []
        for source in ("copilot", "knowledge", "erp"):
            job = await service.enqueue_scheduled_sync(source_service=source, tenant_ids=tenant_ids)
            if job is not None:
                jobs.append(job.id)
    for job_id in jobs:
        await schedule_sync(job_id)


async def _maybe_security_scan() -> None:
    tenant_ids = await _scheduled_tenant_ids()
    if not tenant_ids:
        return
    try:
        async with SessionLocal() as session:
            from app.services.security import SecurityHubService

            await SecurityHubService(session).ingest_and_detect(tenant_ids)
    except Exception:
        logger.exception("scheduled security scan failed")


async def _maybe_daily_report() -> None:
    now = datetime.now(UTC)
    if now.hour != 0 or now.minute > 20:
        return
    async with SessionLocal() as session:
        from app.models.evaluation import EvalJob as _EvalJob
        from app.models.security import SecurityEvent

        job_tenants = list((await session.scalars(select(_EvalJob.tenant_id).distinct())).all())
        event_tenants = list((await session.scalars(select(SecurityEvent.tenant_id).distinct())).all())
        ids = sorted({int(item) for item in job_tenants + event_tenants if item})
        if not ids:
            return
        await GovernanceReportService(session).dispatch_daily(ids)


async def _expire_exhausted(session, now: datetime) -> None:
    """超过重试或超时且没有源 run 的任务标记失败，避免无限恢复。"""
    await session.execute(
        update(EvalJob)
        .where(
            EvalJob.status.in_({"QUEUED", "RUNNING"}),
            EvalJob.source_run_id.is_(None),
            or_(
                EvalJob.attempt >= EvalJob.max_attempts,
                (EvalJob.timeout_at.is_not(None)) & (EvalJob.timeout_at < now),
            ),
        )
        .values(
            status="FAILED",
            error_message="超过重试次数或执行超时",
            finished_at=now,
            lease_until=None,
        )
    )
    await session.execute(
        update(SyncJob)
        .where(
            SyncJob.status.in_({"QUEUED", "RUNNING"}),
            SyncJob.attempt >= SyncJob.max_attempts,
        )
        .values(
            status="FAILED",
            error_message="超过最大重试次数",
            finished_at=now,
            lease_until=None,
        )
    )
    await session.commit()
