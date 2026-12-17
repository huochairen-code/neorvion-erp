"""Redis 锁只用于防并发。任务最终状态写 PostgreSQL。Redis 不可用时退化为数据库状态机。"""

from __future__ import annotations

import logging
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import settings

logger = logging.getLogger(__name__)

_redis: Redis | None = None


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
        current = await redis_client().get(key)
        if current == token:
            await redis_client().delete(key)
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
