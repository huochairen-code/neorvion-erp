"""后台任务。最终状态写 PostgreSQL。Redis 只做锁和可选队列。"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime

from sqlalchemy import or_, select

from app.core.config import settings
from app.db.session import SessionLocal
from app.models.data import SyncJob
from app.models.evaluation import EvalJob
from app.services.data_sync import DataSyncService
from app.services.evaluation import EvaluationHubService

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


async def recover_loop() -> None:
    """服务重启后从数据库捞出 QUEUED 或租约过期的 RUNNING 任务。"""
    while True:
        try:
            now = datetime.now(UTC)
            async with SessionLocal() as session:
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
                                or_(
                                    EvalJob.status == "QUEUED",
                                    (EvalJob.status == "RUNNING")
                                    & ((EvalJob.lease_until.is_(None)) | (EvalJob.lease_until < now)),
                                )
                            )
                        )
                    ).all()
                )
            for job_id in sync_ids:
                await schedule_sync(job_id)
            for job_id in eval_ids:
                await schedule_eval(job_id)
        except Exception:
            logger.exception("platform recover loop failed")
        await asyncio.sleep(max(10, settings.worker_poll_seconds * 10))
