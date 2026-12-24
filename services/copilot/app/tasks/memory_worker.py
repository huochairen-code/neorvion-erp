from __future__ import annotations

import asyncio
import logging
import os
import uuid

from sqlalchemy import text

from app.core.config import settings
from app.core.otel import close_otel, init_otel
from app.core.tenant import TenantContext
from app.db.session import engine, open_tenant_session
from app.memory.runner import MemoryExtractionRunner
from app.tasks.memory_queue import pop_memory_extraction

logger = logging.getLogger(__name__)


async def scan_recoverable_memory_jobs(limit: int = 100) -> list[tuple[int, int, int]]:
    """Redis 丢消息或入队失败时，从 PostgreSQL 扫描可领取的提取任务。"""
    statement = text(
        """
        SELECT tenant_id, user_id, id
        FROM copilot_memory_extraction_jobs
        WHERE (
                status = 'PENDING'
                OR (status = 'RUNNING' AND (lease_until IS NULL OR lease_until <= now()))
                OR (status = 'FAILED' AND retry_count < max_attempts
                    AND (lease_until IS NULL OR lease_until <= now()))
              )
        ORDER BY created_at
        LIMIT :limit
        """
    )
    async with engine.connect() as connection:
        rows = (await connection.execute(statement, {"limit": limit})).all()
    return [(int(row.tenant_id), int(row.user_id), int(row.id)) for row in rows]


async def execute_memory_job(tenant_id: int, user_id: int, job_id: int, owner: str) -> bool:
    from neorvion_observability import start_worker_span

    session = open_tenant_session(tenant_id)
    try:
        context = TenantContext(
            user_id=user_id,
            tenant_id=tenant_id,
            member_id=0,
            is_owner=False,
            role="SYSTEM",
            role_codes=("SYSTEM",),
            permission_codes=frozenset(),
            token_jti="memory-worker",
            token_version=0,
            authz_version=0,
        )
        with start_worker_span(
            "copilot.memory.extract",
            attributes={
                "tenant.id": tenant_id,
                "neorvion.request_type": "MEMORY_EXTRACT",
            },
        ):
            return await MemoryExtractionRunner(session, context, owner).execute(job_id)
    finally:
        await session.close()


async def main() -> None:
    init_otel()
    owner = f"copilot-memory:{os.getpid()}:{uuid.uuid4().hex[:8]}"
    semaphore = asyncio.Semaphore(max(1, settings.memory_max_concurrency))

    async def run_item(item: tuple[int, int, int]) -> None:
        async with semaphore:
            try:
                await execute_memory_job(*item, owner)
            except Exception:
                logger.exception(
                    "memory extraction failed tenant_id=%s user_id=%s job_id=%s",
                    *item,
                )

    logger.info("copilot memory extraction worker started")
    try:
        while True:
            item = await pop_memory_extraction(settings.memory_worker_poll_seconds)
            items = [item] if item else await scan_recoverable_memory_jobs()
            if not items:
                continue
            await asyncio.gather(*(run_item(x) for x in items[: settings.memory_max_concurrency]))
    finally:
        close_otel()


if __name__ == "__main__":
    asyncio.run(main())
