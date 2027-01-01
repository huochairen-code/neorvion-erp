"""进程内 / Redis 熔断。半开只允许一次探测。"""

from __future__ import annotations

import time
from dataclasses import dataclass

from neorvion_model_gateway.types import CircuitState


@dataclass
class _Bucket:
    state: CircuitState = "CLOSED"
    failures: int = 0
    opened_at: float = 0.0
    half_open_inflight: bool = False


class MemoryCircuitStore:
    def __init__(self) -> None:
        self._items: dict[str, _Bucket] = {}

    def _bucket(self, key: str) -> _Bucket:
        return self._items.setdefault(key, _Bucket())

    async def state(self, key: str) -> tuple[CircuitState, int]:
        item = self._bucket(key)
        return item.state, item.failures

    async def on_success(self, key: str) -> CircuitState:
        item = self._bucket(key)
        item.state = "CLOSED"
        item.failures = 0
        item.half_open_inflight = False
        return item.state

    async def on_failure(self, key: str, *, threshold: int, cooldown_seconds: float) -> CircuitState:
        item = self._bucket(key)
        item.failures += 1
        if item.state == "HALF_OPEN" or item.failures >= threshold:
            item.state = "OPEN"
            item.opened_at = time.monotonic()
            item.half_open_inflight = False
        return item.state

    def allow(self, key: str, *, cooldown_seconds: float) -> bool:
        item = self._bucket(key)
        if item.state == "CLOSED":
            return True
        if item.state == "OPEN":
            if time.monotonic() - item.opened_at >= cooldown_seconds:
                item.state = "HALF_OPEN"
                item.half_open_inflight = True
                return True
            return False
        if item.state == "HALF_OPEN":
            if item.half_open_inflight:
                return False
            item.half_open_inflight = True
            return True
        return True
