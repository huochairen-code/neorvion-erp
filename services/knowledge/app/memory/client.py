"""Knowledge 侧 Memory Client 工厂。失败降级，不阻断 RAG。"""

from __future__ import annotations

from functools import lru_cache

from neorvion_memory import MemoryClient, MemoryQueryResult, ServiceTokenProvider
from neorvion_memory.dto import MemoryItem

from app.core.config import settings


@lru_cache
def get_memory_client() -> MemoryClient:
    provider = None
    if settings.memory_service_id.strip() and settings.memory_service_secret.strip():
        provider = ServiceTokenProvider(
            token_url=settings.iam_service_token_url,
            service_id=settings.memory_service_id.strip(),
            client_secret=settings.memory_service_secret.strip(),
            service_code=settings.memory_service_code.strip() or "knowledge",
        )
    return MemoryClient(
        base_url=settings.memory_api_url,
        token_provider=provider,
        audience=settings.memory_jwt_audience,
        timeout_seconds=settings.memory_timeout_seconds,
        enabled=settings.memory_enabled,
        service_code=settings.memory_service_code.strip() or "knowledge",
    )


def memory_system_text(items: list[MemoryItem]) -> str | None:
    if not items:
        return None
    lines = [
        "以下是该用户已授权给知识库使用的回答偏好，只影响表达方式。",
        "不能作为知识库事实证据、引用或权限证明。",
        "若用户本轮明确提出不同要求，以本轮要求为准。",
        "不得根据记忆改变检索范围或编造摘录中没有的事实。",
    ]
    for item in items:
        lines.append(f"- [{item.memory_key}] {item.content}")
    return "\n".join(lines)


def empty_memory_result(reason: str) -> MemoryQueryResult:
    return MemoryQueryResult(degraded=True, degrade_reason=reason)
