"""异常分类与安全重试。只在 Harness 控制层重试，避免 SDK / HTTP / Graph 多层放大。

写工具、权限错误、预算耗尽、取消、循环、结果未知的写操作一律不重试。
401 不在本层刷新认证。幂等键由业务层生成，重试不得换新键。
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from app.core.exceptions import AppError
from app.harness.errors import (
    CODE_CANCELLED,
    CODE_RETRY_EXHAUSTED,
    stop_error,
    stop_reason_of,
)
from app.intent.registry import WRITE_TOOLS

T = TypeVar("T")

# 明确可重试：临时网络、限流、5xx、连接/读超时。
RETRYABLE_CODES = frozenset(
    {
        42960,
        42970,
        50260,
        50262,
        50266,
        50270,
        50274,
        50460,
        50461,
        50462,
        50470,
        50472,
        50474,
        50481,
    }
)

# 明确不可重试：参数、权限、预算、取消、循环、熔断、恢复阻断。
NON_RETRYABLE_CODES = frozenset(
    {
        40070,
        40071,
        40072,
        40076,
        40094,
        40160,
        40370,
        40372,
        40373,
        40374,
        40378,
        40379,
        40388,
        40980,
        40986,
        42272,
        42972,
        42973,
        42974,
        42975,
        42976,
        42978,
        42979,
        42980,
        42981,
        42983,
        49900,
        50361,
        50370,
        50374,
        50381,
        50384,
    }
)


@dataclass(slots=True)
class RetryDecision:
    retryable: bool
    code: int | None
    reason: str
    retry_after: float | None = None


@dataclass(slots=True)
class RetryPolicy:
    """指数退避 + 抖动。max_attempts 是额外重试次数，不含第一次。"""

    max_attempts: int = 2
    base_delay_seconds: float = 0.2
    max_delay_seconds: float = 2.0
    jitter: float = 0.2
    sleep: Callable[[float], Awaitable[None]] | None = None

    def classify(self, exc: BaseException) -> RetryDecision:
        if isinstance(exc, AppError):
            reason = stop_reason_of(exc)
            if reason in {
                "BUDGET_EXCEEDED",
                "LOOP_DETECTED",
                "CANCELLED",
                "CIRCUIT_OPEN",
                "RECOVERY_BLOCKED",
                "RETRY_EXHAUSTED",
            }:
                return RetryDecision(False, exc.code, reason or "stop")
            if exc.code in NON_RETRYABLE_CODES:
                return RetryDecision(False, exc.code, "non_retryable")
            if exc.code in RETRYABLE_CODES:
                retry_after = _retry_after(exc)
                return RetryDecision(True, exc.code, "transient", retry_after)
            if exc.status_code in {408, 429, 500, 502, 503, 504}:
                return RetryDecision(True, exc.code, "transient_http")
            return RetryDecision(False, exc.code, "business")
        if isinstance(exc, (TimeoutError, ConnectionError, OSError)):
            return RetryDecision(True, None, "transport")
        return RetryDecision(False, None, "unknown")

    def delay_for(self, attempt: int, retry_after: float | None = None) -> float:
        if retry_after is not None and retry_after >= 0:
            return min(float(retry_after), self.max_delay_seconds)
        expo = self.base_delay_seconds * (2 ** max(0, attempt - 1))
        capped = min(expo, self.max_delay_seconds)
        if self.jitter <= 0:
            return capped
        return max(0.0, capped * (1.0 - self.jitter + random.random() * self.jitter * 2))

    async def run(
        self,
        factory: Callable[[], Awaitable[T]],
        *,
        consume_retry: Callable[[], int] | None = None,
        remaining_seconds: Callable[[], float | None] | None = None,
        cancelled: Callable[[], Awaitable[bool]] | None = None,
        write_unsafe: bool = False,
        on_attempt: Callable[[int, RetryDecision | None], None] | None = None,
    ) -> T:
        """执行可重试调用。write_unsafe 时最多一次，超时不得再打。"""
        last_error: BaseException | None = None
        attempts = 1 + max(0, self.max_attempts)
        if write_unsafe:
            attempts = 1
        for attempt in range(1, attempts + 1):
            if cancelled is not None and await cancelled():
                raise stop_error("CANCELLED", code=CODE_CANCELLED, status_code=499)
            if remaining_seconds is not None:
                left = remaining_seconds()
                if left is not None and left <= 0:
                    raise stop_error("RUN_TIMEOUT", code=50482, status_code=504)
            if on_attempt is not None:
                on_attempt(attempt, None)
            try:
                return await factory()
            except Exception as exc:
                last_error = exc
                decision = self.classify(exc)
                if on_attempt is not None:
                    on_attempt(attempt, decision)
                if write_unsafe or not decision.retryable:
                    raise
                if attempt >= attempts:
                    if self.max_attempts <= 0:
                        raise
                    raise stop_error(
                        "RETRY_EXHAUSTED",
                        code=CODE_RETRY_EXHAUSTED,
                        status_code=429,
                        data={
                            "attempt": attempt,
                            "error_code": decision.code,
                            "retryable": True,
                        },
                    ) from exc
                if consume_retry is not None:
                    consume_retry()
                delay = self.delay_for(attempt, decision.retry_after)
                if remaining_seconds is not None:
                    left = remaining_seconds()
                    if left is not None:
                        if left <= 0:
                            raise stop_error("RUN_TIMEOUT", code=50482, status_code=504) from exc
                        delay = min(delay, max(0.0, left - 0.05))
                sleeper = self.sleep or asyncio.sleep
                await sleeper(delay)
        assert last_error is not None
        raise last_error


def is_write_tool(name: str) -> bool:
    return name in WRITE_TOOLS or name.startswith("mcp__")


def _retry_after(exc: AppError) -> float | None:
    if not isinstance(exc.data, dict):
        return None
    raw = exc.data.get("retry_after")
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if value >= 0 else None
