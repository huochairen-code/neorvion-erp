"""对话成功完成后创建提取任务。不阻塞 Chat/SSE，不在 Runtime 中调用提取 LLM。"""

from __future__ import annotations

import logging

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.tenant import TenantContext
from app.models.conversation import MessageStatus
from app.models.memory import MemoryExtractionJob
from app.repositories.memories import MemoryRepository
from app.tasks.memory_queue import enqueue_memory_extraction

logger = logging.getLogger(__name__)


async def schedule_memory_extraction(
    session: AsyncSession,
    context: TenantContext,
    *,
    conversation_id: int,
    user_message_id: int | None,
    assistant_message_id: int,
    agent_run_id: int | None = None,
    business_task_id: int | None = None,
) -> int | None:
    """在用户消息和最终回答已经成功持久化后调用。

    失败、取消、不完整对话不得进入这里。同一助手消息重复完成靠唯一约束幂等。
    Redis 入队失败时任务保持 PENDING，由 Worker 补偿扫描领取。
    """
    if not settings.memory_extraction_enabled:
        return None
    repo = MemoryRepository(session, context.tenant_id, context.user_id)
    if not await repo.auto_extract_enabled():
        return None
    assistant = await repo.owned_message(assistant_message_id)
    if assistant is None or assistant.status != MessageStatus.COMPLETED.value:
        return None
    if assistant.role != "assistant":
        return None
    user = None
    if user_message_id is not None:
        user = await repo.owned_message(user_message_id)
        if user is not None and user.status != MessageStatus.COMPLETED.value:
            return None
    existing = await repo.job_by_assistant(assistant_message_id)
    if existing is not None:
        if existing.status == "PENDING":
            await enqueue_memory_extraction(context.tenant_id, context.user_id, existing.id)
        return existing.id
    job = MemoryExtractionJob(
        tenant_id=context.tenant_id,
        user_id=context.user_id,
        conversation_id=conversation_id,
        user_message_id=user_message_id,
        assistant_message_id=assistant_message_id,
        agent_run_id=agent_run_id,
        business_task_id=business_task_id,
        status="PENDING",
        max_attempts=settings.memory_max_attempts,
    )
    session.add(job)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        existing = await repo.job_by_assistant(assistant_message_id)
        return existing.id if existing is not None else None
    queued = await enqueue_memory_extraction(context.tenant_id, context.user_id, job.id)
    if not queued:
        logger.warning(
            "memory extraction job persisted but redis enqueue failed job_id=%s",
            job.id,
        )
    return job.id


async def schedule_after_completed_turn(
    session: AsyncSession,
    context: TenantContext,
    turn: object,
    *,
    agent_run_id: int | None = None,
) -> None:
    """Chat 完成路径的统一入口。任何异常都不得回传给原始对话。"""
    try:
        await schedule_memory_extraction(
            session,
            context,
            conversation_id=int(getattr(turn, "conversation_id")),
            user_message_id=getattr(turn, "user_message_id", None),
            assistant_message_id=int(getattr(turn, "message_id")),
            agent_run_id=agent_run_id,
            business_task_id=getattr(turn, "business_task_id", None),
        )
    except Exception:
        logger.exception(
            "schedule memory extraction failed conversation_id=%s message_id=%s",
            getattr(turn, "conversation_id", None),
            getattr(turn, "message_id", None),
        )
