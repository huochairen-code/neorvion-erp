"""按模块给出最小必要上下文。禁止无差别把整段会话广播给所有消费者。"""

from __future__ import annotations

from typing import Any

from app.context.envelope import ContextEnvelope, ContextView, ResolverSeed
from app.core.config import settings
from app.memory.context import memory_system_text

_AGENT_ENTITY_HINTS: dict[str, tuple[str, ...]] = {
    "sales_agent": ("sales_order", "customer", "sku"),
    "inventory_agent": ("sku", "warehouse", "sales_order"),
    "procurement_agent": ("purchase_order", "supplier", "sku"),
    "knowledge_agent": (),
}


def seed_for_resolver(seed: ResolverSeed) -> dict[str, Any]:
    """TaskResolver 只要当前句、候选任务摘要、极短近期用户句。"""
    return {
        "text": seed.current_message,
        "candidates": seed.candidates,
        "recent_user_texts": seed.recent_user_texts[-4:],
        "focus_task_id": seed.focus_task_id,
    }


def for_intent(envelope: ContextEnvelope) -> list[dict[str, str]]:
    """Intent 只要任务内近期用户/助手文本，用于指代，不带工具协议。"""
    return envelope.recent_dicts(limit=settings.intent_context_max_messages)


def for_skill_selector(envelope: ContextEnvelope) -> str:
    """Skill Selector 用当前目标 + 已确认参数键，不读其他任务历史。"""
    parts = [envelope.original_query]
    if envelope.task_goal and envelope.task_goal != envelope.original_query:
        parts.append(f"当前任务：{envelope.task_goal[:200]}")
    if envelope.confirmed_params:
        parts.append("已确认参数：" + ",".join(sorted(envelope.confirmed_params)[:12]))
    return "\n".join(parts)


def for_single_agent(envelope: ContextEnvelope) -> list[dict[str, Any]]:
    messages = list(envelope.model_messages())
    prefix: list[dict[str, Any]] = []
    memory_text = memory_system_text(envelope.memories)
    if memory_text:
        prefix.append({"role": "system", "content": memory_text})
    if envelope.summary_text:
        prefix.append(
            {
                "role": "system",
                "content": (
                    "以下是当前业务任务的历史摘要，不能替代实时库存、金额、审批状态。"
                    "关键实体以结构化记录为准。\n"
                    f"{envelope.summary_text}"
                ),
            }
        )
    if envelope.entities:
        refs = "、".join(
            f"{item.get('kind')}={item.get('value')}"
            for item in envelope.entities
            if item.get("trusted") and item.get("value")
        )
        if refs:
            prefix.append(
                {
                    "role": "system",
                    "content": (
                        f"当前任务可继承的定位实体：{refs}。"
                        "库存、金额和订单状态必须重新查询；不得继承旧审批授权。"
                    ),
                }
            )
    return [*prefix, *messages]


def for_specialist(envelope: ContextEnvelope, agent_name: str, query: str) -> str:
    """专业 Agent 不共享父历史 messages，只拿本专业相关目标与实体。"""
    hints = _AGENT_ENTITY_HINTS.get(agent_name, ())
    entities = [
        item
        for item in envelope.entities
        if item.get("trusted") and (not hints or item.get("kind") in hints)
    ]
    parts = [query[: settings.multi_agent_context_chars]]
    if envelope.task_goal:
        parts.append(f"当前任务目标：{envelope.task_goal[:200]}")
    if entities:
        refs = "、".join(f"{item.get('kind')}={item.get('value')}" for item in entities)
        parts.append(f"可定位实体：{refs}。实时数据必须重新查询。")
    return "\n".join(parts)[: settings.multi_agent_context_chars]


def for_supervisor(query: str, results_json: str) -> str:
    """Supervisor 只看专业结果，不回放会话历史。"""
    return f"用户问题：{query}\n专业结果：{results_json}"[: settings.multi_agent_result_chars]


def for_rag_retrieval(envelope: ContextEnvelope) -> str:
    """知识检索使用改写后的独立问题；没有改写则用原文。"""
    if envelope.rewrite.triggered and envelope.rewrite.used_query:
        return envelope.rewrite.used_query
    return envelope.original_query


def for_rag_generation(envelope: ContextEnvelope) -> list[dict[str, str]]:
    """生成阶段可看当前任务内少量对话，帮助组织答案，检索已经完成。"""
    return envelope.recent_dicts(limit=4)


def describe_view(view: ContextView) -> str:
    labels = {
        "task_resolver": "当前消息与候选任务",
        "intent": "任务内近期对话",
        "skill_selector": "当前目标与已确认参数",
        "single_agent": "任务历史与工具协议",
        "specialist": "专业目标与相关实体",
        "supervisor": "专业结构化结果",
        "rag_retrieval": "独立检索问题",
        "rag_generation": "当前任务近期对话",
    }
    return labels[view]
