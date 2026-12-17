"""必要时才触发的知识检索 Query Rewrite。不改写完整问题，不把结果当 ERP 参数。"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

from app.context.envelope import QueryRewriteTrace
from app.core.config import settings
from app.intent.context import _ANAPHORA, _SHORT
from app.intent.query import describe_query

logger = logging.getLogger(__name__)

_KNOWLEDGE_HINT = re.compile(
    r"制度|审批|流程|规定|政策|办法|如何办理|怎么审批|知识库|规范|权限申请|超过",
)
_ERP_HINT = re.compile(
    r"订单|库存|SKU|sku|售后|金额最大|排名|仓库|商品|客户|采购单",
)
_INCOMPLETE = re.compile(r"^(那|那么|如果|要是|超过|不到).{0,24}$")


def looks_knowledge_question(text: str) -> bool:
    return bool(_KNOWLEDGE_HINT.search(text))


def looks_complete_knowledge_question(text: str) -> bool:
    stripped = text.strip()
    if len(stripped) < 8:
        return False
    if _ANAPHORA.search(stripped) or _SHORT.fullmatch(stripped) or _INCOMPLETE.match(stripped):
        return False
    if stripped.endswith("呢") and len(stripped) < 16:
        return False
    return bool(_KNOWLEDGE_HINT.search(stripped)) and not _ANAPHORA.search(stripped)


def should_rewrite_for_knowledge(text: str) -> bool:
    """完整独立问题不改写；指代/残缺且像制度追问时才考虑改写。"""
    stripped = text.strip()
    if not stripped:
        return False
    if looks_complete_knowledge_question(stripped):
        return False
    query = describe_query(stripped)
    if query.shape in {"RANK", "DETAIL", "TREND"} and _ERP_HINT.search(stripped):
        return False
    if not looks_knowledge_question(stripped) and not _ANAPHORA.search(stripped) and not _INCOMPLETE.match(stripped):
        return False
    return bool(_ANAPHORA.search(stripped) or _INCOMPLETE.match(stripped) or stripped.endswith("呢"))


def _history_topic(history: list[dict[str, Any]], entities: list[dict[str, Any]]) -> tuple[str, list[int]]:
    topics: list[str] = []
    source_ids: list[int] = []
    for item in reversed(history):
        if item.get("role") != "user":
            continue
        content = str(item.get("content") or "").strip()
        if looks_knowledge_question(content) and looks_complete_knowledge_question(content):
            topics.append(content[:200])
            if item.get("id"):
                source_ids.append(int(item["id"]))
            break
        if looks_knowledge_question(content):
            topics.append(content[:200])
            if item.get("id"):
                source_ids.append(int(item["id"]))
            if len(topics) >= 2:
                break
    for entity in entities:
        if entity.get("trusted") and entity.get("kind") in {"policy", "knowledge_topic"}:
            topics.append(str(entity.get("value") or ""))
    return " ".join(reversed(topics)).strip(), source_ids


def _rule_rewrite(original: str, topic: str) -> str | None:
    if not topic:
        return None
    stripped = original.strip()
    if "超过" in stripped or "不到" in stripped:
        return f"{topic}。补充问题：{stripped}"
    if _ANAPHORA.search(stripped) or _INCOMPLETE.match(stripped) or stripped.endswith("呢"):
        return f"{topic}。补充问题：{stripped}"
    return None


async def rewrite_knowledge_query(
    *,
    original: str,
    history: list[dict[str, Any]],
    entities: list[dict[str, Any]],
    task_goal: str = "",
    adapter: Any | None = None,
) -> QueryRewriteTrace:
    """面向知识库检索的改写。ERP 工具参数解析不走这里。

    失败、超时、主题不明时降级为原文，并沿用现有澄清，而不是编造实体。
    """
    original = original.strip()
    if not should_rewrite_for_knowledge(original):
        return QueryRewriteTrace(
            triggered=False,
            original_query=original,
            rewritten_query=None,
            reason="complete_or_not_knowledge",
            used_query=original,
            target="skipped",
        )
    topic, source_ids = _history_topic(history, entities)
    if not topic and task_goal and looks_knowledge_question(task_goal):
        topic = task_goal[:200]
    if not topic:
        return QueryRewriteTrace(
            triggered=False,
            original_query=original,
            rewritten_query=None,
            reason="anaphora_unresolved",
            used_query=original,
            target="skipped",
        )
    ruled = _rule_rewrite(original, topic)
    if ruled and not adapter:
        return QueryRewriteTrace(
            triggered=True,
            original_query=original,
            rewritten_query=ruled,
            reason="rule_anaphora",
            source_message_ids=source_ids,
            used_query=ruled,
            target="knowledge_retrieval",
        )
    if not settings.query_rewrite_enabled:
        used = ruled or original
        return QueryRewriteTrace(
            triggered=bool(ruled),
            original_query=original,
            rewritten_query=ruled,
            reason="rewrite_disabled" if not ruled else "rule_anaphora",
            source_message_ids=source_ids,
            used_query=used,
            target="knowledge_retrieval" if ruled else "skipped",
        )
    started = time.perf_counter()
    if adapter is None:
        used = ruled or original
        return QueryRewriteTrace(
            triggered=bool(ruled),
            original_query=original,
            rewritten_query=ruled,
            reason="rule_anaphora" if ruled else "no_adapter",
            source_message_ids=source_ids,
            used_query=used,
            target="knowledge_retrieval" if ruled else "skipped",
        )
    prompt = (
        "把用户的追问改写成可以独立检索企业知识库的完整问题。"
        "只能使用给定背景，不得编造订单号、金额、SKU、审批人或流程步骤。"
        "不要改变用户意图。若背景不足以确定指代，返回原文。"
        "只输出 JSON：{\"query\": \"...\", \"reason\": \"...\"}。\n"
        f"{json.dumps({'original': original, 'topic': topic, 'task_goal': task_goal[:200]}, ensure_ascii=False)}"
    )
    try:
        import asyncio

        answer, _usage = await asyncio.wait_for(
            adapter.complete(
                [
                    {"role": "system", "content": "你只输出 JSON 对象。"},
                    {"role": "user", "content": prompt},
                ]
            ),
            timeout=settings.query_rewrite_timeout_seconds,
        )
        data = json.loads(str(answer).strip().strip("`"))
        rewritten = str(data.get("query") or "").strip() if isinstance(data, dict) else ""
        if not rewritten or rewritten == original:
            used = ruled or original
            return QueryRewriteTrace(
                triggered=bool(ruled),
                original_query=original,
                rewritten_query=ruled,
                reason="llm_kept_original",
                source_message_ids=source_ids,
                model=settings.chat_model,
                latency_ms=int((time.perf_counter() - started) * 1000),
                used_query=used,
                target="knowledge_retrieval" if ruled else "skipped",
            )
        return QueryRewriteTrace(
            triggered=True,
            original_query=original,
            rewritten_query=rewritten[:1000],
            reason=str((data or {}).get("reason") or "llm_rewrite")[:80],
            source_message_ids=source_ids,
            model=settings.chat_model,
            latency_ms=int((time.perf_counter() - started) * 1000),
            used_query=rewritten[:1000],
            target="knowledge_retrieval",
        )
    except Exception:
        logger.info("query_rewrite_failed original=%s", original[:80])
        used = ruled or original
        return QueryRewriteTrace(
            triggered=bool(ruled),
            original_query=original,
            rewritten_query=ruled,
            reason="rewrite_failed_degraded",
            source_message_ids=source_ids,
            latency_ms=int((time.perf_counter() - started) * 1000),
            used_query=used,
            target="knowledge_retrieval" if ruled else "skipped",
        )
