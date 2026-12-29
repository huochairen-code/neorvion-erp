import logging

from redis.exceptions import RedisError

from app.core.config import settings
from app.tasks.queue import async_redis

logger = logging.getLogger(__name__)


async def enqueue_creative_task(tenant_id: int, task_id: int) -> bool:
    """Redis 只唤醒 Worker；任务状态以 PostgreSQL 为准。"""
    try:
        await async_redis().lpush(settings.creative_queue_key, f"{tenant_id}:{task_id}")
        return True
    except RedisError:
        logger.warning("creative enqueue unavailable tenant_id=%s task_id=%s", tenant_id, task_id)
        return False


async def pop_creative_task(timeout: int = 2) -> tuple[int, int] | None:
    try:
        item = await async_redis().brpop(settings.creative_queue_key, timeout=timeout)
    except RedisError:
        return None
    if not item:
        return None
    try:
        tenant, task = item[1].split(":", 1)
        return int(tenant), int(task)
    except (ValueError, IndexError):
        logger.warning("discard invalid creative queue item")
        return None


async def hit_generate_rate_limit(tenant_id: int, user_id: int) -> bool:
    """True 表示已超限。Redis 不可用时返回 False，改由 PostgreSQL 计数兜底。"""
    key = f"copilot:creative:rpm:{tenant_id}:{user_id}"
    try:
        client = async_redis()
        current = await client.incr(key)
        if current == 1:
            await client.expire(key, 60)
        return int(current) > settings.creative_user_rpm
    except RedisError:
        return False
