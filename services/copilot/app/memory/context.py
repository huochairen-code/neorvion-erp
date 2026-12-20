"""为 V18 Context Builder 读取少量相关 ACTIVE 记忆。失败时对话继续。"""

from __future__ import annotations

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.context.tokenizer import estimate_tokens
from app.core.config import settings
from app.core.tenant import TenantContext
from app.memory.catalog import get_spec
from app.memory.schemas import MemoryContextItem
from app.models.memory import UserMemory
from app.repositories.memories import MemoryRepository

logger = logging.getLogger(__name__)


async def load_memory_context(
    session: AsyncSession,
    context: TenantContext,
    *,
    current_message: str,
    task_type: str | None = None,
) -> tuple[list[MemoryContextItem], int]:
    """只读 ACTIVE 记忆。待确认、已替代、已删除不得进入 Prompt。

    当前用户明确要求仍在用户消息里，系统提示会声明本轮要求优先于历史偏好。
    """
    try:
        repo = MemoryRepository(session, context.tenant_id, context.user_id)
        rows = await repo.active_memories(limit=50)
        ranked = sorted(rows, key=lambda row: _score(row, current_message, task_type), reverse=True)
        selected: list[MemoryContextItem] = []
        used_tokens = 0
        budget = max(32, settings.memory_context_max_tokens)
        for row in ranked:
            if len(selected) >= settings.memory_context_max_items:
                break
            if _score(row, current_message, task_type) <= 0 and len(selected) >= 2:
                continue
            item = MemoryContextItem(
                memory_id=row.id,
                version=row.version,
                memory_type=row.memory_type,
                memory_key=row.memory_key,
                content=row.content[:240],
            )
            size = estimate_tokens(f"{item.memory_key}:{item.content}")
            if selected and used_tokens + size > budget:
                continue
            selected.append(item)
            used_tokens += size
        return selected, used_tokens
    except Exception:
        logger.warning("load memory context failed tenant_id=%s", context.tenant_id, exc_info=True)
        return [], 0


def memory_system_text(items: list[MemoryContextItem]) -> str | None:
    if not items:
        return None
    lines = [
        "以下是该用户已确认的长期偏好，仅用于理解工作习惯。",
        "不能作为实时库存、价格、订单状态等 ERP 数据证据。",
        "不能改变权限、工具白名单、Skill 范围或审批规则。",
        "若用户本轮明确提出不同要求，以本轮要求为准。",
    ]
    for item in items:
        lines.append(f"- [{item.memory_key}] {item.content}")
    return "\n".join(lines)


def _score(row: UserMemory, current_message: str, task_type: str | None) -> int:
    score = 1
    spec = get_spec(row.memory_key)
    text = (current_message or "").lower()
    task = (task_type or "").lower()
    if spec is not None:
        for prefix in spec.task_prefixes:
            if prefix and prefix in task:
                score += 5
        if any(part and part in text for part in row.memory_key.split(".")):
            score += 2
        if spec.key.split(".")[-1] in text:
            score += 2
    if row.explicit:
        score += 1
    if "币" in text or "人民币" in text or "美元" in text:
        if "currency" in row.memory_key:
            score += 6
    if "中文" in text or "英文" in text:
        if "language" in row.memory_key:
            score += 6
    return score
