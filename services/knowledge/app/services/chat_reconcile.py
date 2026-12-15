"""Knowledge Chat 孤儿 STREAMING 收敛。

Knowledge 没有 Copilot 那样的 Redis 租约。进程崩溃后，助手消息可能一直停在 STREAMING。
后台扫描只处理明显过期的行；同会话 120 秒内的新请求仍由 ChatService._begin_turn 拒绝或收敛。
不 Resume 半截模型生成。
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text, update

from app.core.config import settings
from app.db.session import engine, open_tenant_session
from app.models.rag import Message, MessageRole, MessageStatus

logger = logging.getLogger(__name__)


async def scan_stale_streaming(limit: int = 100) -> list[tuple[int, int]]:
    age = max(60, settings.chat_streaming_orphan_seconds)
    statement = text(
        """
        SELECT tenant_id, id
        FROM messages
        WHERE role = 'ASSISTANT'
          AND status = 'STREAMING'
          AND created_at < now() - (:age * interval '1 second')
        ORDER BY created_at ASC
        LIMIT :limit
        """
    )
    async with engine.connect() as connection:
        rows = (await connection.execute(statement, {"age": age, "limit": limit})).all()
    return [(int(row.tenant_id), int(row.id)) for row in rows]


async def fail_stale_streaming(tenant_id: int, message_id: int) -> None:
    session = open_tenant_session(tenant_id)
    try:
        row = await session.scalar(
            select(Message).where(Message.tenant_id == tenant_id, Message.id == message_id)
        )
        if row is None or row.role != MessageRole.ASSISTANT.value:
            return
        if row.status != MessageStatus.STREAMING.value:
            return
        age = datetime.now(UTC) - (row.created_at or datetime.now(UTC))
        if age < timedelta(seconds=max(60, settings.chat_streaming_orphan_seconds)):
            return
        await session.execute(
            update(Message)
            .where(
                Message.tenant_id == tenant_id,
                Message.id == message_id,
                Message.status == MessageStatus.STREAMING.value,
            )
            .values(
                status=MessageStatus.FAILED.value,
                error_message="生成中断，已收敛异常 STREAMING 状态",
            )
        )
        await session.commit()
        logger.info(
            "ORPHAN_STREAMING_RECONCILED tenant_id=%s message_id=%s",
            tenant_id,
            message_id,
        )
    finally:
        await session.close()


async def reconcile_stale_streaming() -> None:
    try:
        for tenant_id, message_id in await scan_stale_streaming():
            await fail_stale_streaming(tenant_id, message_id)
    except Exception:
        logger.exception("knowledge chat streaming reconciliation failed")
