import logging

from redis.exceptions import RedisError

from app.core.config import settings
from app.tasks.queue import async_redis

logger = logging.getLogger(__name__)


async def enqueue_memory_extraction(tenant_id: int, user_id: int, job_id: int) -> bool:
    """Redis 只投递租户、用户和任务 ID；记忆正文与 Prompt 不进队列。"""
    try:
        await async_redis().lpush(
            settings.memory_queue_key, f"{tenant_id}:{user_id}:{job_id}"
        )
        return True
    except RedisError:
        logger.warning(
            "memory extraction enqueue unavailable tenant_id=%s job_id=%s",
            tenant_id,
            job_id,
        )
        return False


async def pop_memory_extraction(timeout: int = 3) -> tuple[int, int, int] | None:
    try:
        item = await async_redis().brpop(settings.memory_queue_key, timeout=timeout)
    except RedisError:
        return None
    if not item:
        return None
    try:
        tenant, user, job = item[1].split(":", 2)
        return int(tenant), int(user), int(job)
    except (ValueError, IndexError):
        logger.warning("discard invalid memory extraction queue item")
        return None
