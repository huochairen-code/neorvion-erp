from __future__ import annotations

from types import SimpleNamespace

import pytest
from app.context.budget import apply_history_budget, apply_runtime_budget, compress_tool_results
from app.context.builder import ContextBuilder
from app.context.envelope import ContextEnvelope, TokenBudgetReport
from app.context.rewrite import looks_complete_knowledge_question, rewrite_knowledge_query, should_rewrite_for_knowledge
from app.context.summary import extractive_summary, should_summarize
from app.context.views import for_intent, for_rag_retrieval, for_single_agent, for_skill_selector, for_specialist
from app.core.exceptions import AppError
from app.execution.context import PreparedExecutionContext, apply_constraint_intersection, capture_prepared_context
from app.graph.workflow import AgentRuntime
from app.tools.executor import ToolRuntime
from app.core.tenant import TenantContext


def _tenant() -> TenantContext:
    return TenantContext(
        user_id=11,
        tenant_id=7,
        member_id=1,
        is_owner=False,
        role="OPERATOR",
        role_codes=("OPERATOR",),
        permission_codes=frozenset({"copilot:use"}),
        token_jti="v18",
        token_version=1,
        authz_version=1,
    )


def _envelope(**overrides) -> ContextEnvelope:
    payload = dict(
        tenant_id=7,
        user_id=11,
        conversation_id=1,
        task_id=9,
        current_message="查它的库存",
        original_query="查它的库存",
        task_goal="查订单 SO2026000004",
        task_type="sales_order.query",
        entities=[{"kind": "sales_order", "value": "SO2026000004", "trusted": True}],
        history_messages=[
            {"role": "user", "content": "查订单 SO2026000004"},
            {"role": "assistant", "content": "已查到订单"},
            {"role": "user", "content": "查它的库存"},
        ],
        loaded_message_ids=[1, 2],
        token=TokenBudgetReport(window=8192, used=200, remaining=6000, method="estimate"),
    )
    payload.update(overrides)
    return ContextEnvelope(**payload)


def test_complete_knowledge_question_is_not_rewritten() -> None:
    text = "采购金额超过5万元时需要经过哪些审批流程？"
    assert looks_complete_knowledge_question(text)
    assert should_rewrite_for_knowledge(text) is False


@pytest.mark.asyncio
async def test_followup_knowledge_question_is_rewritten_from_task_history() -> None:
    result = await rewrite_knowledge_query(
        original="那超过5万呢？",
        history=[{"role": "user", "content": "采购审批制度是怎样的？", "id": 3}],
        entities=[],
        task_goal="采购审批制度",
    )
    assert result.triggered is True
    assert result.target == "knowledge_retrieval"
    assert "采购审批" in (result.used_query or "")
    assert "超过" in (result.used_query or "")
    assert result.original_query == "那超过5万呢？"


def test_views_do_not_broadcast_full_history() -> None:
    envelope = _envelope()
    intent = for_intent(envelope)
    assert all(item["role"] in {"user", "assistant"} for item in intent)
    assert for_skill_selector(envelope).startswith("查它的库存")
    specialist = for_specialist(envelope, "inventory_agent", "查库存")
    assert "SO2026000004" in specialist
    assert for_rag_retrieval(envelope) == "查它的库存"
    messages = for_single_agent(envelope)
    assert any("定位实体" in str(item.get("content")) for item in messages if item.get("role") == "system")


def test_token_budget_keeps_current_user_and_compresses_tools() -> None:
    history = []
    for index in range(20):
        history.extend(
            [
                {"role": "user", "content": f"问题{index} " + "库存查询。" * 40},
                {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{"id": f"c{index}", "type": "function", "function": {"name": "get_inventory", "arguments": "{}"}}],
                },
                {"role": "tool", "tool_call_id": f"c{index}", "content": ("库存数量999 " * 80)},
                {"role": "assistant", "content": f"回答{index}"},
            ]
        )
    history.append({"role": "user", "content": "当前仓库库存呢？"})
    trimmed, reasons, report = apply_history_budget(history, budget=800, summary_text="历史查询过库存，实体以结构化记录为准")
    assert trimmed[-1]["content"] == "当前仓库库存呢？"
    assert report.trim_steps
    assert reasons
    compressed, changed = compress_tool_results(history)
    assert changed is True
    assert any("预算压缩" in str(item.get("content")) for item in compressed if item.get("role") == "tool")


def test_token_budget_raises_when_protected_content_cannot_fit() -> None:
    huge = {"role": "user", "content": "关键业务实体 SO999 " + ("订单" * 5000)}
    with pytest.raises(AppError) as exc:
        apply_history_budget([huge], budget=20)
    assert exc.value.code == 41390


def test_runtime_budget_protects_system_and_latest_user() -> None:
    messages = [{"role": "system", "content": "系统规则"}]
    for index in range(12):
        messages.append({"role": "user", "content": f"旧问题{index}" + "分析。" * 30})
        messages.append({"role": "assistant", "content": "旧回答" + "结果。" * 30})
    messages.append({"role": "user", "content": "现在问这个"})
    packed, steps = apply_runtime_budget(messages, system_prompt="系统规则")
    assert packed[0]["role"] == "system"
    assert packed[-1]["content"] == "现在问这个"
    assert steps == ["runtime_trim"] or estimate_under(messages)


def estimate_under(messages) -> bool:
    from app.context.tokenizer import estimate_payload
    from app.core.config import settings

    return estimate_payload(messages) <= settings.conversation_context_tokens


def test_summary_does_not_replace_structured_entities() -> None:
    text = extractive_summary(
        task_goal="查订单 SO1",
        entities=[{"kind": "sales_order", "value": "SO1", "trusted": True}],
        confirmed={"order_no": "SO1"},
        user_texts=["查订单", "查库存"],
        covered_ids=[1, 2, 3],
    )
    assert "SO1" in text
    assert "结构化记录" in text
    assert should_summarize([{"role": "user", "content": "a"}] * 3, existing_covered=None) is False
    assert should_summarize(
        [{"id": i, "role": "user", "content": "问题" * 200} for i in range(20)],
        existing_covered=None,
    )


def test_prepared_execution_context_v18_still_intersects_tools() -> None:
    context = _tenant()
    runtime = AgentRuntime(
        tools=ToolRuntime(
            tenant=context,
            access_token="secret-token",
            erp_audience_authorized=True,
            allowed_tools=frozenset({"get_inventory", "list_sales_orders"}),
        ),
        effective_task="查库存",
        rewritten_query="采购金额超过5万元如何审批",
        rewrite_reason="rule_anaphora",
        loaded_message_ids=[1, 2],
        summary_version=2,
    )
    turn = SimpleNamespace(conversation_id=3, message_id=90, client_request_id="cid", user_message_id=8)
    prepared = capture_prepared_context(
        turn=turn,
        auth=SimpleNamespace(context=context, request_id="req-1", skill_mode="AUTO", skill_key=None),
        runtime=runtime,
        skill_session=None,
        intent_resolution=None,
        original_message="那超过5万呢？",
    )
    assert prepared.schema_version == "v18"
    assert "secret-token" not in str(prepared.model_dump())
    assert prepared.rewritten_query
    rebuilt = AgentRuntime(
        tools=ToolRuntime(
            tenant=context,
            access_token="new-token",
            erp_audience_authorized=True,
            allowed_tools=frozenset({"get_inventory", "search_knowledge"}),
        )
    )
    apply_constraint_intersection(rebuilt, prepared)
    assert rebuilt.tools.allowed_tools == frozenset({"get_inventory"})
    assert rebuilt.rewritten_query == prepared.rewritten_query
    assert rebuilt.tools.knowledge_query["used_query"] == prepared.rewritten_query


def test_envelope_public_debug_omits_prompts() -> None:
    debug = _envelope().public_debug()
    assert "system" not in str(debug).lower() or "System Prompt" not in str(debug)
    assert debug["business_task_id"] == 9
    assert "history_message_count" in debug


def test_builder_does_not_import_resolver_cycle() -> None:
    import app.context.builder as builder_mod
    import app.business_tasks.resolver as resolver_mod

    assert "TaskResolver" not in builder_mod.__dict__
    assert "ContextBuilder" not in resolver_mod.__dict__
    assert ContextBuilder.__name__ == "ContextBuilder"


@pytest.mark.asyncio
async def test_search_knowledge_uses_rewritten_query_not_erp_args(monkeypatch) -> None:
    from app.tools.executor import ToolExecutor
    from app.tools.registry import build_tool_registry
    from app.tools.schemas import SearchKnowledgeArgs

    captured: dict = {}

    class FakeKnowledge:
        async def search(self, payload, **_kwargs):
            captured.update(payload)
            return {"items": [], "strategy": "HYBRID"}

    executor = ToolExecutor(build_tool_registry(), client=SimpleNamespace(), knowledge_client=FakeKnowledge())
    runtime = ToolRuntime(
        tenant=_tenant(),
        access_token="t",
        erp_audience_authorized=True,
        knowledge_audience_authorized=True,
        knowledge_query={
            "original_query": "那超过5万呢？",
            "rewritten_query": "采购金额超过5万元时需要经过哪些审批流程？",
            "used_query": "采购金额超过5万元时需要经过哪些审批流程？",
        },
    )
    args = SearchKnowledgeArgs(query="那超过5万呢？", knowledge_base_ids=[1])
    result = await executor._search_knowledge(args, runtime)
    assert captured["query"].startswith("采购金额超过")
    assert result["rewrite_applied"] is True
    assert "order_id" not in captured
