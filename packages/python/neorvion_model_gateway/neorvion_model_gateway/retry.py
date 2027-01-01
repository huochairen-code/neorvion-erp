"""统一重试分类。Provider 适配器不得再重试；Harness 在网关接入后不再重试同一模型 HTTP。"""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from neorvion_model_gateway.errors import GatewayError

T = TypeVar("T")

RETRYABLE_CODES = frozenset({42960, 42970, 42991, 50260, 50262, 50266, 50270, 50460, 50461, 50462})
NON_RETRYABLE_CODES = frozenset(
    {
        40070,
        40071,
        40094,
        40095,
        40096,
        40160,
        40370,
        40991,
        42990,
        42992,
        42993,
        49900,
        50361,
        50390,
        50391,
    }
)


@dataclass(frozen=True, slots=True)
class RetryDecision:
    retryable: bool
    reason: str
    retry_after: float | None = None


def classify(exc: BaseException) -> RetryDecision:
    code = getattr(exc, "code", None)
    status = getattr(exc, "status_code", None)
    retryable_flag = getattr(exc, "retryable", None)
    data = getattr(exc, "data", None)
    retry_after = None
    if isinstance(data, dict):
        try:
            retry_after = float(data.get("retry_after"))
        except (TypeError, ValueError):
            retry_after = None
    if retryable_flag is False:
        return RetryDecision(False, "flag", retry_after)
    if code in NON_RETRYABLE_CODES:
        return RetryDecision(False, "non_retryable", retry_after)
    if code in RETRYABLE_CODES:
        return RetryDecision(True, "transient", retry_after)
    if status in {408, 429, 500, 502, 503, 504}:
        return RetryDecision(True, "transient_http", retry_after)
    if isinstance(exc, (TimeoutError, ConnectionError, OSError)):
        return RetryDecision(True, "transport", retry_after)
    if isinstance(exc, GatewayError) and exc.retryable:
        return RetryDecision(True, "gateway", retry_after)
    return RetryDecision(False, "unknown", retry_after)


class RetryPolicy:
    def __init__(
        self,
        *,
        max_attempts: int = 2,
        base_delay_seconds: float = 0.2,
        max_delay_seconds: float = 2.0,
        jitter: float = 0.2,
    ) -> None:
        self.max_attempts = max(0, max_attempts)
        self.base_delay_seconds = base_delay_seconds
        self.max_delay_seconds = max_delay_seconds
        self.jitter = jitter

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
        streamed_output: Callable[[], bool] | None = None,
    ) -> T:
        attempts = 1 + self.max_attempts
        last: BaseException | None = None
        for attempt in range(1, attempts + 1):
            try:
                return await factory()
            except Exception as exc:
                last = exc
                decision = classify(exc)
                if streamed_output is not None and streamed_output():
                    raise
                if not decision.retryable or attempt >= attempts:
                    raise
                await asyncio.sleep(self.delay_for(attempt, decision.retry_after))
        assert last is not None
        raise last


def error_payload(exc: BaseException) -> dict[str, Any]:
    return {
        "type": type(exc).__name__,
        "message": str(getattr(exc, "message", exc)),
        "code": getattr(exc, "code", None),
        "status_code": getattr(exc, "status_code", None),
        "retryable": classify(exc).retryable,
    }
