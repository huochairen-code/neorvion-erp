import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from app.agents.router import AgentRouter
from app.business_tasks.entities import infer_task_type
from app.business_tasks.resolver import TaskResolver
from app.business_tasks.schemas import EntityRef, TaskCandidate, TaskResolveRequest
from app.core.config import settings
from app.intent.context import ContextResolver
from app.intent.service import IntentUnderstandingService
from app.skills.applicability import assess_skill, pending_relation
from app.skills.catalog import SkillCatalogEntry
from app.skills.inputs import SkillInputCollector
from app.skills.selector import SkillSelector
from app.tools.registry import build_tool_registry
from app.tools.schemas import ListAfterSalesArgs

QUESTION = "帮我看下某个sku的销售情况"
CORRECTION = "重新开始：帮我看下某个sku的销售情况，不是销售订单，而是sku！！！"
SKU = "SKU0000000002"
ORDER = "SO2026000004"


def candidate(task_type, missing=(), refs=(), status="WAITING_INPUT"):
    return TaskCandidate(1, status, QUESTION, task_type, 1, missing, refs,
                         expires_at=datetime.now(UTC) + timedelta(minutes=10), origin_message_id=10)


def resolve(text, focus):
    return TaskResolver().resolve(TaskResolveRequest(text, 1, 21, "test", focus_task_id=focus.id, candidates=(focus,)))


@pytest.mark.asyncio
@pytest.mark.parametrize("message", [QUESTION, CORRECTION, f"查询 {SKU} 最近30天销量"])
async def test_sku_sales_selects_inventory_not_order_even_without_v15(monkeypatch, message):
    monkeypatch.setattr(settings, "skill_selector_mode", "HYBRID")
    catalog = [
        SkillCatalogEntry(1, 11, "inventory-analysis", "库存风险分析", "库存覆盖销量", 1),
        SkillCatalogEntry(2, 22, "sales-order-review", "销售订单审查", "销售订单审查", 1),
    ]
    assert AgentRouter().route(message).agents == ("inventory_agent",)
    assert infer_task_type(message) == "inventory.sku_sales_analysis"
    assert (await SkillSelector().select(message, catalog)).selected.skill_key == "inventory-analysis"
    context = ContextResolver().resolve(tenant_id=1, user_id=2, conversation_id=3, current_text=message)
    result = await IntentUnderstandingService().resolve(context, force_mode="ENABLED")
    assert result.resolved_intents == ("inventory.sku_sales_analysis",)
    assert result.routing_plan.skill_keys == ("inventory-analysis",)
    assert assess_skill(message, ["analyze_inventory_coverage"], allowed_agents=["inventory_agent"], skill_key="inventory-analysis")[0]
    assert not assess_skill(message, ["get_sales_order"], skill_key="sales-order-review")[0]


def test_sku_and_date_complete_only_their_own_pending():
    schema = json.loads((Path(__file__).resolve().parents[1] / "skills/inventory-analysis.json").read_text(encoding="utf-8"))["version"]["input_schema"]
    collector = SkillInputCollector()
    first = collector.collect(QUESTION, schema)
    assert set(first.missing) == {"sku_code", "start_date", "end_date"}
    waiting = candidate("inventory.sku_sales_analysis", first.missing)
    assert resolve(SKU, waiting).relation == "SUPPLEMENT_INPUT"
    assert pending_relation(SKU, missing_fields=list(first.missing), skill_key="inventory-analysis") == "SUPPLEMENT"
    second = collector.collect(SKU, schema, first.values)
    assert second.values["sku_code"] == SKU
    assert set(second.missing) == {"start_date", "end_date"}
    waiting = candidate("inventory.sku_sales_analysis", second.missing, (EntityRef("sku", SKU),))
    assert resolve("最近30天", waiting).relation == "SUPPLEMENT_INPUT"
    assert collector.collect("最近30天", schema, second.values).ready
    assert resolve(SKU, candidate("sales_order.query", ("order_id",))).relation == "NEW_TASK"
    assert pending_relation(SKU, missing_fields=["order_id"], skill_key="sales-order-review") == "NEW_TASK"
    assert resolve(CORRECTION, candidate("sales_order.query", ("order_id",))).relation == "NEW_TASK"
    assert pending_relation(CORRECTION, missing_fields=["order_id"], skill_key="sales-order-review") == "NEW_TASK"


@pytest.mark.asyncio
async def test_order_after_sale_followup_inherits_only_focused_order():
    focus = candidate("sales_order.query", refs=(EntityRef("sales_order", ORDER, source_message_id=10),), status="COMPLETED")
    result = resolve("查询售后记录", focus)
    assert result.relation == "NEW_TASK" and result.task_type == "after_sale.query"
    assert [ref.value for ref in result.inherit_entities] == [ORDER]
    assert resolve("分析近期售后情况", focus).inherit_entities == ()
    multiple = candidate("sales_order.query", refs=(EntityRef("sales_order", ORDER), EntityRef("sales_order", "SO2026000005")), status="COMPLETED")
    assert resolve("查询售后记录", multiple).relation == "AMBIGUOUS"
    context = ContextResolver().resolve(tenant_id=1, user_id=2, conversation_id=3, current_text=f"查询售后记录\n当前订单号：{ORDER}。")
    intent = await IntentUnderstandingService().resolve(context, force_mode="ENABLED")
    assert intent.resolved_intents == ("sales.after_sale_query",)
    assert intent.routing_plan.agents == ("sales_agent",)
    assert intent.routing_plan.skill_policy == "SKIP"
    tool = build_tool_registry().get("list_after_sales")
    assert tool.permission == "after_sale:read"
    assert ListAfterSalesArgs(sales_order_id=123).sales_order_id == 123
    with pytest.raises(ValueError):
        ListAfterSalesArgs(sales_order_id=ORDER)

@pytest.mark.asyncio
async def test_scoped_after_sale_lookup_and_executor_cannot_query_wrong_order(monkeypatch):
    import httpx
    from app.ai.types import ModelToolCall
    from app.core.exceptions import AppError
    from app.erp.client import ErpApiClient
    from app.execution.context import PreparedExecutionContext, apply_constraint_intersection
    from app.graph.workflow import AgentRuntime
    from app.intent.after_sale import prepare_order_after_sale_scope
    from app.tools.executor import ToolExecutor, ToolRuntime

    from conftest import make_context

    paths = []
    def handler(request):
        paths.append(request.url.path)
        assert request.headers["X-Tenant-ID"] == "7"
        if request.url.path.endswith("/sales-orders"):
            assert request.url.params["order_no_exact"] == ORDER
            items = [{"id": 123, "order_no": ORDER}]
        else:
            assert request.url.path.endswith("/after-sales")
            assert request.url.params["sales_order_id"] == "123"
            items = []
        return httpx.Response(200, json={"code": 0, "data": {"items": items, "total": len(items), "page": 1, "page_size": 20}})

    client = ErpApiClient(base_url="https://erp.test", connect_timeout=1, read_timeout=1, transport=httpx.MockTransport(handler))
    monkeypatch.setattr("app.skills.chat.get_erp_client", lambda: client)
    context = make_context(extra_permissions={"order:read", "after_sale:read"})
    def runtime():
        return AgentRuntime(tools=ToolRuntime(tenant=context, access_token="test-token", erp_audience_authorized=True))
    current = runtime()
    assert await prepare_order_after_sale_scope(context, current, ORDER, "查询售后记录", "scope1") is None
    assert current.tools.order_after_sale_id == 123
    assert current.tools.allowed_tools == frozenset({"list_after_sales"})
    assert current.confirmed_inputs["order_after_sale_id"] == 123

    prepared = PreparedExecutionContext(request_id="scope1", tenant_id=7, user_id=11, conversation_id=1,
        assistant_message_id=2, original_message="查询售后记录", confirmed_inputs=current.confirmed_inputs,
        allowed_tools=list(current.tools.allowed_tools))
    rebuilt = runtime()
    apply_constraint_intersection(rebuilt, PreparedExecutionContext.model_validate_json(prepared.model_dump_json()))
    executor = ToolExecutor(build_tool_registry(), client)
    try:
        with pytest.raises(AppError, match="工具参数无效"):
            await executor.execute(ModelToolCall(id="wrong", name="list_after_sales", arguments='{"sales_order_id":456}'), rebuilt.tools)
        result = await executor.execute(ModelToolCall(id="right", name="list_after_sales", arguments="{}"), rebuilt.tools)
        assert result.data["total"] == 0
        assert result.evidences[0]["metadata"]["sales_order_id"] == 123
        assert paths == ["/api/v1/sales-orders", "/api/v1/after-sales"]
    finally:
        await client.aclose()

@pytest.mark.asyncio
async def test_pending_service_really_advances_sku_then_date():
    from types import SimpleNamespace

    from app.skills.pending import PendingSkillPrompt, PendingSkillService, ResumedSkillInput

    from conftest import make_context

    config = json.loads((Path(__file__).resolve().parents[1] / "skills/inventory-analysis.json").read_text(encoding="utf-8"))["version"]
    row = SimpleNamespace(id=41, conversation_id=12, skill_id=3, skill_version_id=19,
        missing_fields=config["input_schema"]["required"].copy(), selection_snapshot={"selected_skill_keys": ["inventory-analysis"], "origin_task": QUESTION},
        last_client_request_id="original", expires_at=datetime.now(UTC) + timedelta(minutes=10),
        plan_snapshot={}, status="COLLECTING_INPUT", collected_input={}, clarification="请补充SKU及日期")
    skill = SimpleNamespace(id=3, skill_key="inventory-analysis", name="库存风险分析", description="SKU 销量及库存覆盖")
    version = SimpleNamespace(id=19, version=1, source_metadata={}, **config)

    class Session:
        async def scalar(self, _statement):
            return row

        async def execute(self, _statement):
            return SimpleNamespace(first=lambda: (skill, version))

        async def commit(self):
            pass

    service = PendingSkillService(Session(), make_context(extra_permissions=set(config["required_permissions"])))
    second = await service.resume(12, SKU, "sku-request")
    assert isinstance(second, PendingSkillPrompt)
    assert row.status == "COLLECTING_INPUT"
    assert row.collected_input["sku_code"] == SKU
    assert row.missing_fields == ["start_date", "end_date"]
    final = await service.resume(12, "最近30天", "date-request")
    assert isinstance(final, ResumedSkillInput)
    assert row.status == "READY"
    assert final.values["sku_code"] == SKU
