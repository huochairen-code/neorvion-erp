"""RPM / TPM / 并发。Redis 是计数器，不是预算账本。

Key:
  mgw:rpm:{provider}:{model}:{yyyyMMddHHmm} TTL 120s
  mgw:tpm:{provider}:{model}:{yyyyMMddHHmm} TTL 120s
  mgw:inflight:{scope}:{id} TTL 120s
  mgw:cb:{provider}:{model} TTL 600s
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from neorvion_model_gateway.errors import RateLimitedError, RedisUnavailableError

RPM_TTL = 120
INFLIGHT_TTL = 120
CB_TTL = 600


def minute_stamp(now: datetime | None = None) -> str:
    current = now or datetime.now(UTC)
    return current.strftime("%Y%m%d%H%M")


def rpm_key(provider: str, model: str, now: datetime | None = None) -> str:
    return f"mgw:rpm:{provider}:{model}:{minute_stamp(now)}"


def tpm_key(provider: str, model: str, now: datetime | None = None) -> str:
    return f"mgw:tpm:{provider}:{model}:{minute_stamp(now)}"


def inflight_key(scope: str, ident: str) -> str:
    return f"mgw:inflight:{scope}:{ident}"


def circuit_key(provider: str, model: str) -> str:
    return f"mgw:cb:{provider}:{model}"


class MemoryLimiter:
    def __init__(self) -> None:
        self.available_flag = True
        self._counters: dict[str, int] = {}
        self._inflight: dict[str, int] = {}

    async def available(self) -> bool:
        return self.available_flag

    async def acquire(self, *, key: str, limit: int, window_seconds: int) -> bool:
        current = self._counters.get(key, 0) + 1
        if current > limit:
            return False
        self._counters[key] = current
        return True

    async def add(self, *, key: str, amount: int, limit: int, window_seconds: int) -> bool:
        current = self._counters.get(key, 0) + amount
        if current > limit:
            return False
        self._counters[key] = current
        return True

    async def incr_inflight(self, *, key: str, limit: int) -> bool:
        current = self._inflight.get(key, 0) + 1
        if current > limit:
            return False
        self._inflight[key] = current
        return True

    async def decr_inflight(self, *, key: str) -> None:
        current = self._inflight.get(key, 0) - 1
        self._inflight[key] = max(0, current)


class RedisLimiter:
    def __init__(self, client: Any) -> None:
        self.client = client

    async def available(self) -> bool:
        try:
            return bool(await self.client.ping())
        except Exception:
            return False

    async def acquire(self, *, key: str, limit: int, window_seconds: int) -> bool:
        try:
            value = await self.client.incr(key)
            if int(value) == 1:
                await self.client.expire(key, window_seconds)
            return int(value) <= limit
        except Exception as exc:
            raise RedisUnavailableError(data={"key": key}) from exc

    async def add(self, *, key: str, amount: int, limit: int, window_seconds: int) -> bool:
        try:
            value = await self.client.incrby(key, amount)
            if int(value) == amount:
                await self.client.expire(key, window_seconds)
            return int(value) <= limit
        except Exception as exc:
            raise RedisUnavailableError(data={"key": key}) from exc

    async def incr_inflight(self, *, key: str, limit: int) -> bool:
        try:
            value = await self.client.incr(key)
            await self.client.expire(key, INFLIGHT_TTL)
            if int(value) > limit:
                await self.client.decr(key)
                return False
            return True
        except Exception as exc:
            raise RedisUnavailableError(data={"key": key}) from exc

    async def decr_inflight(self, *, key: str) -> None:
        try:
            value = await self.client.decr(key)
            if int(value) <= 0:
                await self.client.delete(key)
        except Exception:
            return


async def enforce_limits(
    limiter: MemoryLimiter | RedisLimiter,
    *,
    provider: str,
    model: str,
    tenant_id: int | None,
    rpm: int | None,
    tpm: int | None,
    tpm_amount: int,
    model_concurrency: int | None,
    tenant_concurrency: int | None,
    hard: bool,
) -> list[str]:
    held: list[str] = []
    if not await limiter.available():
        if hard:
            raise RedisUnavailableError()
        return held
    if rpm is not None:
        key = rpm_key(provider, model)
        if not await limiter.acquire(key=key, limit=rpm, window_seconds=RPM_TTL):
            raise RateLimitedError(data={"kind": "RPM", "limit": rpm})
    if tpm is not None and tpm_amount:
        key = tpm_key(provider, model)
        if not await limiter.add(key=key, amount=tpm_amount, limit=tpm, window_seconds=RPM_TTL):
            raise RateLimitedError(data={"kind": "TPM", "limit": tpm})
    if model_concurrency is not None:
        key = inflight_key("model", f"{provider}:{model}")
        if not await limiter.incr_inflight(key=key, limit=model_concurrency):
            raise RateLimitedError(data={"kind": "MODEL_CONCURRENCY", "limit": model_concurrency})
        held.append(key)
    if tenant_concurrency is not None and tenant_id is not None:
        key = inflight_key("tenant", str(tenant_id))
        if not await limiter.incr_inflight(key=key, limit=tenant_concurrency):
            raise RateLimitedError(data={"kind": "TENANT_CONCURRENCY", "limit": tenant_concurrency})
        held.append(key)
    return held
