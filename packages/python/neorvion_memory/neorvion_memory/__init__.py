"""跨服务记忆客户端。禁止在此包放入 Copilot ORM、Repository 或数据库连接。"""

from neorvion_memory.client import MemoryClient, ServiceTokenProvider, empty_query_result
from neorvion_memory.dto import (
    MemoryCandidateRequest,
    MemoryCandidateResult,
    MemoryItem,
    MemoryQueryRequest,
    MemoryQueryResult,
)
from neorvion_memory.errors import (
    MemoryAuthError,
    MemoryError,
    MemoryUnavailableError,
    MemoryValidationError,
)

__all__ = [
    "MemoryAuthError",
    "MemoryCandidateRequest",
    "MemoryCandidateResult",
    "MemoryClient",
    "MemoryError",
    "MemoryItem",
    "MemoryQueryRequest",
    "MemoryQueryResult",
    "MemoryUnavailableError",
    "MemoryValidationError",
    "ServiceTokenProvider",
    "empty_query_result",
]
