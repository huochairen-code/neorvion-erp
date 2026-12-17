"""按任务边界的增量历史摘要。失败降级为原文窗口；绝不删除原始消息。"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.context.tokenizer import estimate_payload
from app.core.config import settings
from app.core.tenant import TenantContext
from app.models.context import TaskSummary, TaskSummaryStatus

logger = logging.getLogger(__name__)


def should_summarize(messages: list[dict[str, Any]], *, existing_covered: int | None) -> bool:
    """达到消息数或估算 token 阈值才摘要。短窗口继续用原文。"""
    if len(messages) < settings.context_summary_trigger_messages:
        if estimate_payload(messages) < settings.context_summary_trigger_tokens:
            return False
    newest = 0
    for item in messages:
        ident = item.get("id")
        if isinstance(ident, int):
            newest = max(newest, ident)
    if existing_covered is not None and newest and newest <= existing_covered:
        return False
    return len(messages) >= settings.context_summary_trigger_messages or estimate_payload(
        messages
    ) >= settings.context_summary_trigger_tokens


def extractive_summary(
    *,
    task_goal: str,
    entities: list[dict[str, Any]],
    confirmed: dict[str, Any],
    user_texts: list[str],
    covered_ids: list[int],
) -> str:
    """不调用模型的可复述摘要。实体仍以结构化记录为准，摘要只帮助压缩闲聊原文。"""
    parts = [f"任务目标：{task_goal[:200]}" if task_goal else "任务目标：未命名"]
    trusted = [
        f"{item.get('kind')}={item.get('value')}"
        for item in entities
        if item.get("trusted") and item.get("value")
    ]
    if trusted:
        parts.append("已确认实体：" + "、".join(trusted[:12]))
    keys = [key for key in confirmed if key not in {"effective_task"}]
    if keys:
        parts.append("已确认参数键：" + ",".join(keys[:12]) + "（值以 Task 结构化记录为准，摘要不是实时数据）")
    if user_texts:
        parts.append("近期用户问题：" + " / ".join(text[:80] for text in user_texts[-6:]))
    parts.append(f"已覆盖消息 ID：{covered_ids[0]}..{covered_ids[-1]}" if covered_ids else "尚无已覆盖消息")
    return "\n".join(parts)


class TaskSummaryService:
    """读写 copilot_task_summaries。并发用版本唯一约束；GENERATING 部分唯一防止双写。"""

    def __init__(self, session: AsyncSession, context: TenantContext) -> None:
        self.session = session
        self.context = context

    async def latest_ready(self, conversation_id: int, task_id: int) -> TaskSummary | None:
        return await self.session.scalar(
            select(TaskSummary)
            .where(
                TaskSummary.tenant_id == self.context.tenant_id,
                TaskSummary.user_id == self.context.user_id,
                TaskSummary.conversation_id == conversation_id,
                TaskSummary.business_task_id == task_id,
                TaskSummary.status == TaskSummaryStatus.READY.value,
            )
            .order_by(TaskSummary.version.desc())
        )

    async def maybe_update(
        self,
        *,
        conversation_id: int,
        task_id: int,
        task_goal: str,
        entities: list[dict[str, Any]],
        confirmed: dict[str, Any],
        rows: list[Any],
        adapter: Any | None = None,
    ) -> TaskSummary | None:
        """尝试生成下一版摘要。失败或冲突时返回已有 READY 摘要，聊天继续用原文+旧摘要。"""
        try:
            ready = await self.latest_ready(conversation_id, task_id)
        except Exception:
            logger.info("task_summary_lookup_failed task_id=%s", task_id)
            return None
        if ready is not None and getattr(ready, "status", None) != TaskSummaryStatus.READY.value:
            ready = None
        history = [
            {
                "id": int(getattr(row, "id", 0) or 0),
                "role": row.role,
                "content": row.content,
            }
            for row in rows
            if getattr(row, "role", None) in {"user", "assistant"}
        ]
        covered = getattr(ready, "covered_through_message_id", None) if ready is not None else None
        if not should_summarize(history, existing_covered=covered):
            return ready
        keep = settings.context_summary_keep_recent_turns * 2
        compact = history[:-keep] if len(history) > keep else history[:-2]
        if not compact:
            return ready
        ids = [int(item["id"]) for item in compact if item.get("id")]
        user_texts = [str(item["content"]) for item in compact if item.get("role") == "user"]
        content = extractive_summary(
            task_goal=task_goal,
            entities=entities,
            confirmed=confirmed,
            user_texts=user_texts,
            covered_ids=ids,
        )
        # 预检事务里只用抽取摘要，避免边持有 Session 边打模型。LLM 摘要留给显式离线路径。
        if adapter is not None:
            llm = await self._llm_summary(adapter, getattr(ready, "content", "") if ready else "", compact)
            if llm:
                content = llm
        version = (int(getattr(ready, "version", 0) or 0) + 1) if ready is not None else 1
        row = TaskSummary(
            tenant_id=self.context.tenant_id,
            user_id=self.context.user_id,
            conversation_id=conversation_id,
            business_task_id=task_id,
            version=version,
            status=TaskSummaryStatus.GENERATING.value,
            content="",
            covered_through_message_id=ids[-1] if ids else None,
            source_message_ids=ids,
            model_name="extractive" if adapter is None else settings.chat_model,
        )
        try:
            async with self.session.begin_nested():
                self.session.add(row)
                await self.session.flush()
                row.content = content
                row.status = TaskSummaryStatus.READY.value
                row.generated_at = datetime.now(UTC)
                await self.session.flush()
            return row
        except IntegrityError:
            logger.info("task_summary_conflict task_id=%s version=%s", task_id, version)
            return await self.latest_ready(conversation_id, task_id)
        except Exception:
            logger.info("task_summary_failed task_id=%s", task_id)
            return ready

    async def _llm_summary(self, adapter: Any, previous: str, compact: list[dict[str, Any]]) -> str | None:
        import asyncio
        import json

        payload = {
            "previous": previous[:1500],
            "messages": [
                {"role": item.get("role"), "content": str(item.get("content") or "")[:240]}
                for item in compact[-20:]
            ],
        }
        prompt = (
            "增量更新当前业务任务的对话摘要。保留目标、已确认实体编号、未决问题。"
            "不要把库存、金额、审批结果写成当前事实。不要删除未知信息去编造。"
            "只输出摘要正文。\n"
            f"{json.dumps(payload, ensure_ascii=False)}"
        )
        try:
            answer, _usage = await asyncio.wait_for(
                adapter.complete(
                    [
                        {"role": "system", "content": "你是任务摘要器，只输出纯文本摘要。"},
                        {"role": "user", "content": prompt},
                    ]
                ),
                timeout=settings.query_rewrite_timeout_seconds,
            )
            text = str(answer or "").strip()
            return text[:4000] if text else None
        except Exception:
            return None
