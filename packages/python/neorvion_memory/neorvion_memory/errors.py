"""Memory Client 异常。不含记忆正文、用户 Token 或服务密钥。"""

from __future__ import annotations


class MemoryError(Exception):
    """记忆调用失败的基类。"""

    def __init__(self, message: str, *, code: int = 50090, status_code: int = 500) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


class MemoryAuthError(MemoryError):
    """401/403：不得重试或切换更高权限身份。"""


class MemoryUnavailableError(MemoryError):
    """超时或上游不可用。调用方应降级为空记忆，不能阻断问答。"""


class MemoryValidationError(MemoryError):
    """请求或响应校验失败。"""
