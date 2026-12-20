"""PostgreSQL 任务领取。Redis 锁只是辅助，最终以数据库 CAS 为准。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import and_, or_, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.data import SyncJob
from app.models.evaluation import EvalJob


def worker_id() -> str:
    return settings.worker_id or f"platform-{uuid4().hex[:12]}"


async def claim_sync_job(session: AsyncSession, job_id: int, *, owner: str) -> SyncJob | None:
    now = datetime.now(UTC)
    lease = now + timedelta(seconds=settings.job_lease_seconds)
    timeout = now + timedelta(seconds=settings.sync_timeout_seconds)
    stmt = (
        update(SyncJob)
        .where(
            SyncJob.id == job_id,
            SyncJob.attempt < SyncJob.max_attempts,
            or_(
                SyncJob.status == "QUEUED",
                and_(
                    SyncJob.status == "RUNNING",
                    or_(SyncJob.lease_until.is_(None), SyncJob.lease_until < now),
                ),
            ),
        )
        .values(
            status="RUNNING",
            worker_id=owner,
            lease_until=lease,
            last_heartbeat_at=now,
            attempt=SyncJob.attempt + 1,
            started_at=now,
            timeout_at=timeout,
        )
        .returning(SyncJob)
    )
    return await session.scalar(stmt)


async def claim_eval_job(session: AsyncSession, job_id: int, *, owner: str) -> EvalJob | None:
    now = datetime.now(UTC)
    lease = now + timedelta(seconds=settings.job_lease_seconds)
    timeout = now + timedelta(seconds=settings.eval_timeout_seconds)
    stmt = (
        update(EvalJob)
        .where(
            EvalJob.id == job_id,
            EvalJob.attempt < EvalJob.max_attempts,
            or_(
                EvalJob.status == "QUEUED",
                and_(
                    EvalJob.status == "RUNNING",
                    or_(EvalJob.lease_until.is_(None), EvalJob.lease_until < now),
                ),
            ),
        )
        .values(
            status="RUNNING",
            worker_id=owner,
            lease_until=lease,
            last_heartbeat_at=now,
            attempt=EvalJob.attempt + 1,
            started_at=now,
            timeout_at=timeout,
        )
        .returning(EvalJob)
    )
    return await session.scalar(stmt)


async def heartbeat_sync(session: AsyncSession, job_id: int, *, owner: str) -> None:
    now = datetime.now(UTC)
    await session.execute(
        update(SyncJob)
        .where(SyncJob.id == job_id, SyncJob.worker_id == owner, SyncJob.status == "RUNNING")
        .values(
            last_heartbeat_at=now,
            lease_until=now + timedelta(seconds=settings.job_lease_seconds),
        )
    )


async def heartbeat_eval(session: AsyncSession, job_id: int, *, owner: str) -> None:
    now = datetime.now(UTC)
    await session.execute(
        update(EvalJob)
        .where(EvalJob.id == job_id, EvalJob.worker_id == owner, EvalJob.status == "RUNNING")
        .values(
            last_heartbeat_at=now,
            lease_until=now + timedelta(seconds=settings.job_lease_seconds),
        )
    )
