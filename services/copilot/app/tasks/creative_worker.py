from __future__ import annotations

import asyncio
import logging
import os
import uuid

from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.core.otel import close_otel, init_otel
from app.db.session import engine, open_tenant_session

from app.models.creative import CreativeTask
from app.services.creative import CreativeRunner, worker_context
from app.tasks.creative_queue import pop_creative_task

logger = logging.getLogger(__name__)


async def scan_recoverable_creative_tasks(limit: int = 50) -> list[tuple[int, int]]:
    """PostgreSQL 是权威来源。Redis 丢消息、入队失败或进程重启后从这里捞回。"""
    statement = text(
        """
        SELECT tenant_id, id
        FROM copilot_creative_tasks
        WHERE status IN ('PENDING','SUBMITTING','RUNNING','IMPORTING')
          AND (poll_after IS NULL OR poll_after <= now())
          AND (lease_until IS NULL OR lease_until <= now())
        ORDER BY created_at ASC
        LIMIT :limit
        """
    )
    try:
        async with engine.connect() as connection:
            rows = (await connection.execute(statement, {"limit": limit})).all()
    except SQLAlchemyError:
        logger.exception("creative recovery scan failed")
        return []
    return [(int(row.tenant_id), int(row.id)) for row in rows]


async def execute_creative_task(tenant_id: int, task_id: int, owner: str) -> bool:
    from neorvion_observability import start_worker_span

    session = open_tenant_session(tenant_id)
    try:
        row = await session.scalar(
            select(CreativeTask).where(
                CreativeTask.tenant_id == tenant_id,
                CreativeTask.id == task_id,
            )
        )
        if row is None:
            return False
        context = worker_context(tenant_id, row.created_by)
        with start_worker_span(
            "copilot.creative.generate",
            attributes={
                "tenant.id": tenant_id,
                "neorvion.request_type": "IMAGE_GENERATION",
                "creative.task_id": task_id,
            },
        ):
            return await CreativeRunner(session, context, owner).tick(task_id)
    finally:
        await session.close()


async def run_creative_loop(stop: asyncio.Event | None = None) -> None:
    owner = f"copilot-creative:{os.getpid()}:{uuid.uuid4().hex[:8]}"
    logger.info("copilot creative worker started owner=%s", owner)
    while stop is None or not stop.is_set():
        try:
            item = await pop_creative_task(settings.creative_worker_poll_seconds)
            items = [item] if item else await scan_recoverable_creative_tasks()
        except Exception:
            logger.exception("creative worker poll failed")
            items = []
        if not items:
            if stop is not None:
                try:
                    await asyncio.wait_for(stop.wait(), timeout=0.2)
                except TimeoutError:
                    pass
            continue
        for tenant_id, task_id in items[: settings.creative_tenant_concurrency]:
            try:
                await execute_creative_task(tenant_id, task_id, owner)
            except Exception:
                logger.exception(
                    "creative task failed tenant_id=%s task_id=%s",
                    tenant_id,
                    task_id,
                )


async def main() -> None:
    init_otel()
    try:
        await run_creative_loop()
    finally:
        close_otel()


if __name__ == "__main__":
    asyncio.run(main())
