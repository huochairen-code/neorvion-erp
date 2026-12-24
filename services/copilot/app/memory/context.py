"""为 V18 Context Builder 读取少量相关 ACTIVE 记忆。失败时对话继续。"""

from __future__ import annotations

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.tenant import TenantContext
from app.memory.schemas import MemoryContextItem

logger = logging.getLogger(__name__)


async def load_memory_context(
    session: AsyncSession,
    context: TenantContext,
    *,
    current_message: str,
    task_type: str | None = None,
) -> tuple[list[MemoryContextItem], int]:
    """只读 ACTIVE 记忆。待确认、已替代、已删除不得进入 Prompt。

    本地 Copilot 不走 HTTP，但与跨服务 API 使用同一套 Policy。
    当前用户明确要求仍在用户消息里，系统提示会声明本轮要求优先于历史偏好。
    """
    try:
        from neorvion_observability import start_span

        from app.memory.gateway import MemoryGateway, local_copilot_caller

        with start_span(
            "copilot.memory.retrieve",
            attributes={"tenant.id": context.tenant_id, "neorvion.request_type": "CHAT"},
        ):
            gateway = MemoryGateway(session, local_copilot_caller(context))
            items, used_tokens, _reason = await gateway.query(
                task_type=task_type,
                current_message=current_message,
                limit=settings.memory_context_max_items,
                token_budget=settings.memory_context_max_tokens,
            )
        return items, used_tokens
    except Exception:
        logger.warning("load memory context failed tenant_id=%s", context.tenant_id, exc_info=True)
        return [], 0


def memory_system_text(items: list[MemoryContextItem]) -> str | None:
    if not items:
        return None
    lines = [
        "以下是该用户已确认的长期偏好，仅用于理解工作习惯，优先级低于本轮明确要求。",
        "不能作为实时库存、价格、订单状态等 ERP 数据证据。",
        "不能作为 IAM 权限证明、知识库事实引用、工具白名单或审批豁免。",
        "若用户本轮明确提出不同要求，以本轮要求为准。",
    ]
    for item in items:
        lines.append(
            f"- [{item.memory_key}|{item.scope}|{item.source_service}] {item.content}"
        )
    return "\n".join(lines)
