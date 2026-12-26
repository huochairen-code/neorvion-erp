from __future__ import annotations

import asyncio
import logging
import os
import time
import uuid

from sqlalchemy import select, text

from app.core.config import settings
from app.core.otel import close_otel, init_otel
from app.db.session import engine, open_tenant_session
from app.models.evaluation import AgentEvaluationRun
from app.evaluation.identity import LIVE_KINDS
from app.evaluation.live import select_runner
from app.tasks.evaluation_queue import pop_evaluation

_live_sema: asyncio.Semaphore | None = None


def _live_semaphore() -> asyncio.Semaphore:
    global _live_sema
    if _live_sema is None:
        _live_sema = asyncio.Semaphore(max(1, settings.evaluation_live_max_concurrency))
    return _live_sema

logger = logging.getLogger(__name__)


async def scan_recoverable_evaluations(limit: int = 100) -> list[tuple[int, int, int]]:
    """Redis 丢消息时从 PostgreSQL 权威状态扫描无租约任务。"""
    statement = text(
        """
        SELECT tenant_id, user_id, id
        FROM copilot_agent_evaluation_runs
        WHERE status IN ('QUEUED','RUNNING')
          AND (lease_until IS NULL OR lease_until <= now())
        ORDER BY created_at
        LIMIT :limit
        """
    )
    async with engine.connect() as connection:
        rows = (await connection.execute(statement, {"limit": limit})).all()
    return [(int(x.tenant_id), int(x.user_id), int(x.id)) for x in rows]


async def execute_evaluation(tenant_id: int, user_id: int, run_id: int, owner: str) -> bool:
    session = open_tenant_session(tenant_id)
    try:
        row = await session.scalar(
            select(AgentEvaluationRun).where(
                AgentEvaluationRun.tenant_id == tenant_id,
                AgentEvaluationRun.user_id == user_id,
                AgentEvaluationRun.id == run_id,
            )
        )
        if row is None:
            return False
        runner_type = select_runner(row.execution_kind)
        if row.execution_kind in LIVE_KINDS:
            async with _live_semaphore():
                return await runner_type(session, tenant_id, user_id, owner).execute(run_id)
        return await runner_type(session, tenant_id, user_id, owner).execute(run_id)
    finally:
        await session.close()


async def cleanup_expired_observability() -> None:
    """按配置清理非业务 ModelCall/Event 观测明细；数据集、Case 与聚合报告不受影响。"""
    days = max(1, settings.evaluation_trace_retention_days)
    async with engine.begin() as connection:
        await connection.execute(
            text(
                "DELETE FROM copilot_model_calls "
                "WHERE completed_at IS NOT NULL "
                "AND completed_at < now() - make_interval(days => :days)"
            ),
            {"days": days},
        )
        await connection.execute(
            text(
                "DELETE FROM copilot_agent_evaluation_run_events "
                "WHERE created_at < now() - make_interval(days => :days)"
            ),
            {"days": days},
        )


async def main() -> None:
    init_otel()
    owner = f"copilot-eval:{os.getpid()}:{uuid.uuid4().hex[:8]}"
    semaphore = asyncio.Semaphore(max(1, settings.evaluation_max_concurrency))
    last_cleanup = 0.0

    async def run_item(item: tuple[int, int, int]) -> None:
        async with semaphore:
            await execute_evaluation(*item, owner)

    try:
        while True:
            item = await pop_evaluation(settings.evaluation_worker_poll_seconds)
            if time.monotonic() - last_cleanup >= 3600:
                await cleanup_expired_observability()
                last_cleanup = time.monotonic()
            items = [item] if item else await scan_recoverable_evaluations()
            if not items:
                continue
            await asyncio.gather(*(run_item(x) for x in items[: settings.evaluation_max_concurrency]))
    finally:
        close_otel()


if __name__ == "__main__":
    from app.core.event_loop import selector_loop_factory

    loop = selector_loop_factory()
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(main())
    finally:
        loop.close()
