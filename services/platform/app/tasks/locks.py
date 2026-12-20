"""Redis 锁只用于防并发。任务最终状态写 PostgreSQL。Redis 不可用时退化为数据库 CAS。"""

from __future__ import annotations

import logging
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import settings

logger = logging.getLogger(__name__)

_redis: Redis | None = None
_UNLOCK_LUA = """
if redis.call('get', KEYS[1]) == ARGV[1] then
  return redis.call('del', KEYS[1])
end
return 0
"""


def redis_client() -> Redis:
    global _redis
    if _redis is None:
        _redis = Redis.from_url(settings.redis_url, decode_responses=True)
    return _redis


async def acquire_lock(key: str, token: str, ttl: int | None = None) -> bool:
    try:
        return bool(
            await redis_client().set(
                key, token, nx=True, ex=ttl or settings.job_lock_ttl_seconds
            )
        )
    except RedisError:
        logger.warning("redis lock unavailable key=%s", key)
        return True


async def release_lock(key: str, token: str) -> None:
    try:
        await redis_client().eval(_UNLOCK_LUA, 1, key, token)
    except RedisError:
        logger.warning("redis unlock unavailable key=%s", key)


async def enqueue(payload: str) -> bool:
    try:
        await redis_client().lpush(settings.job_queue_key, payload)
        return True
    except RedisError:
        logger.warning("redis queue unavailable")
        return False


async def ping_redis() -> bool:
    try:
        return bool(await redis_client().ping())
    except RedisError:
        return False


def lock_key(kind: str, ident: str | int) -> str:
    return f"platform:lock:{kind}:{ident}"


def stream_lock_key(source: str, tenant_id: int, stream: str) -> str:
    return f"platform:lock:stream:{source}:{tenant_id}:{stream}"
