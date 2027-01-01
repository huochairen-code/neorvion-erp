"""网关错误。不含密钥、Prompt 正文或租户业务数据。"""

from __future__ import annotations

from typing import Any


class GatewayError(Exception):
    def __init__(
        self,
        message: str,
        *,
        code: int = 50290,
        status_code: int = 502,
        retryable: bool = False,
        data: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.retryable = retryable
        self.data = data or {}


class BudgetExceededError(GatewayError):
    def __init__(self, message: str = "模型预算不足，已拒绝本次调用", *, data: dict[str, Any] | None = None) -> None:
        super().__init__(message, code=42990, status_code=429, retryable=False, data=data)


class RateLimitedError(GatewayError):
    def __init__(self, message: str = "模型调用超过限流", *, data: dict[str, Any] | None = None) -> None:
        super().__init__(message, code=42991, status_code=429, retryable=True, data=data)


class CircuitOpenError(GatewayError):
    def __init__(self, message: str = "模型熔断器已打开", *, data: dict[str, Any] | None = None) -> None:
        super().__init__(message, code=42992, status_code=429, retryable=False, data=data)


class CapabilityError(GatewayError):
    def __init__(self, message: str = "所选模型不具备所需能力", *, data: dict[str, Any] | None = None) -> None:
        super().__init__(message, code=40095, status_code=400, retryable=False, data=data)


class EmbeddingIncompatibleError(GatewayError):
    def __init__(
        self,
        message: str = "Embedding 模型与索引不兼容，禁止切换",
        *,
        data: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, code=40096, status_code=400, retryable=False, data=data)


class ExperimentMismatchError(GatewayError):
    def __init__(
        self,
        message: str = "严格实验禁止自动切换其他模型",
        *,
        data: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, code=40991, status_code=409, retryable=False, data=data)


class ControlPlaneError(GatewayError):
    def __init__(
        self,
        message: str = "模型治理控制面不可用",
        *,
        data: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, code=50390, status_code=503, retryable=False, data=data)


class PricingRequiredError(GatewayError):
    def __init__(
        self,
        message: str = "缺少价格快照，硬预算受控调用已拒绝",
        *,
        data: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, code=50391, status_code=503, retryable=False, data=data)


class RedisUnavailableError(GatewayError):
    def __init__(
        self,
        message: str = "限流组件不可用，硬限制调用已拒绝",
        *,
        data: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, code=42993, status_code=429, retryable=False, data=data)
