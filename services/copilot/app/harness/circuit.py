"""下游模型服务的进程内熔断。不把 4xx / 权限 / 预算错误计为服务故障。

作用范围：当前进程 + 模型供应商标识，不是某个租户。
Redis 不可用时继续使用内存状态，不得因此放开调用限制。
跨 Worker 共享熔断是 P1，本版不新增 Redis Key。
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from app.core.exceptions import AppError
from app.harness.errors import CODE_CIRCUIT_OPEN, stop_error

CircuitState = Literal["CLOSED", "OPEN", "HALF_OPEN"]

_TRIP_CODES = frozenset({50260, 50262, 50266, 50460, 50461, 50462})


@dataclass(slots=True)
class CircuitBreaker:
    name: str
    failure_threshold: int = 5
    cooldown_seconds: float = 30.0
    half_open_max: int = 1
    state: CircuitState = "CLOSED"
    failures: int = 0
    opened_at: float = 0.0
    half_open_inflight: int = 0
    clock: Callable[[], float] = field(default=time.monotonic)

    def now(self) -> float:
        return float(self.clock())

    def allow(self) -> None:
        now = self.now()
        if self.state == "OPEN":
            if now - self.opened_at >= self.cooldown_seconds:
                self.state = "HALF_OPEN"
                self.half_open_inflight = 0
            else:
                raise stop_error(
                    "CIRCUIT_OPEN",
                    code=CODE_CIRCUIT_OPEN,
                    status_code=503,
                    data={"circuit": self.name, "state": self.state},
                )
        if self.state == "HALF_OPEN" and self.half_open_inflight >= self.half_open_max:
            raise stop_error(
                "CIRCUIT_OPEN",
                code=CODE_CIRCUIT_OPEN,
                status_code=503,
                data={"circuit": self.name, "state": self.state},
            )
        if self.state == "HALF_OPEN":
            self.half_open_inflight += 1

    def record_success(self) -> None:
        self.failures = 0
        self.half_open_inflight = 0
        self.state = "CLOSED"

    def record_failure(self, exc: BaseException) -> None:
        if not _counts_as_downstream_failure(exc):
            if self.state == "HALF_OPEN":
                self.half_open_inflight = max(0, self.half_open_inflight - 1)
            return
        self.failures += 1
        if self.state == "HALF_OPEN" or self.failures >= self.failure_threshold:
            self.state = "OPEN"
            self.opened_at = self.now()
            self.half_open_inflight = 0

    def snapshot(self) -> dict[str, str | int]:
        return {"name": self.name, "state": self.state, "failures": self.failures}


_breakers: dict[str, CircuitBreaker] = {}


def breaker_for(name: str) -> CircuitBreaker:
    from app.core.config import settings

    existing = _breakers.get(name)
    if existing is None:
        existing = CircuitBreaker(
            name=name,
            failure_threshold=max(1, int(settings.harness_circuit_failure_threshold)),
            cooldown_seconds=max(1.0, float(settings.harness_circuit_cooldown_seconds)),
        )
        _breakers[name] = existing
    return existing


def reset_breakers() -> None:
    _breakers.clear()


def _counts_as_downstream_failure(exc: BaseException) -> bool:
    if isinstance(exc, AppError):
        return exc.code in _TRIP_CODES
    return isinstance(exc, (TimeoutError, ConnectionError, OSError))
