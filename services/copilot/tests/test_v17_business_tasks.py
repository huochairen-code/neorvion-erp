from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.business_tasks.entities import extract_entities, infer_task_type
from app.business_tasks.resolver import TaskResolver
from app.business_tasks.schemas import EntityRef, TaskCandidate, TaskResolveRequest
from app.execution.context import PreparedExecutionContext
from app.models.conversation import Message
from app.services.history_context import sanitize_history


def _candidate(**overrides) -> TaskCandidate:
    payload = dict(
        id=1,
        status="WAITING_INPUT",
        goal="分析近期售后情况",
        task_type="after_sale.analysis",
        version=1,
        missing_params=("start_date", "end_date"),
        entity_refs=(),
        confirmed_params={},
        expires_at=datetime.now(UTC) + timedelta(minutes=10),
        origin_message_id=10,
    )
    payload.update(overrides)
    return TaskCandidate(**payload)


def _request(text: str, **overrides) -> TaskResolveRequest:
    payload = dict(
        text=text,
        conversation_id=1,
        user_message_id=21,
        request_id="req-1",
        candidates=(),
        focus_task_id=None,
    )
    payload.update(overrides)
    return TaskResolveRequest(**payload)


def test_order_then_inventory_continues_same_task() -> None:
    order = _candidate(
        status="ACTIVE",
        goal="查订单 SO2026000004",
        task_type="sales_order.query",
        missing_params=(),
        entity_refs=(EntityRef("sales_order", "SO2026000004", source_message_id=10),),
    )
    result = TaskResolver().resolve(
        _request("查它的库存", focus_task_id=1, candidates=(order,))
    )
    assert result.relation == "CONTINUE_TASK"
    assert result.business_task_id == 1
    assert any(item.value == "SO2026000004" for item in result.inherit_entities)


def test_after_sale_waiting_does_not_capture_complete_order_rank() -> None:
    waiting = _candidate()
    result = TaskResolver().resolve(
        _request("查询销售订单中金额最大的订单", focus_task_id=1, candidates=(waiting,))
    )
    assert result.relation == "NEW_TASK"
    assert result.task_type == "sales_order.rank"


def test_date_supplement_binds_alive_waiting_task() -> None:
    waiting = _candidate()
    result = TaskResolver().resolve(_request("最近30天", focus_task_id=1, candidates=(waiting,)))
    assert result.relation == "SUPPLEMENT_INPUT"
    assert result.business_task_id == 1


def test_expired_pending_does_not_take_complete_new_query() -> None:
    expired = _candidate(status="WAITING_INPUT", expires_at=datetime.now(UTC) - timedelta(minutes=1))
    result = TaskResolver().resolve(
        _request("查询销售订单中金额最大的订单", focus_task_id=1, candidates=(expired,))
    )
    assert result.relation == "NEW_TASK"


def test_expired_orphan_param_clarifies() -> None:
    expired = _candidate(status="WAITING_INPUT", expires_at=datetime.now(UTC) - timedelta(minutes=1))
    result = TaskResolver().resolve(_request("最近30天", focus_task_id=1, candidates=(expired,)))
    assert result.relation == "AMBIGUOUS"
    assert "过期" in (result.clarification or "")


def test_continue_刚才那个_clarifies_when_multiple_open() -> None:
    a = _candidate(id=1, status="ACTIVE", goal="查订单 A", task_type="sales_order.query", missing_params=())
    b = _candidate(id=2, status="SUSPENDED", goal="分析售后", task_type="after_sale.analysis")
    result = TaskResolver().resolve(_request("继续刚才那个", candidates=(a, b)))
    assert result.relation == "AMBIGUOUS"
    assert {item.id for item in result.candidates} == {1, 2}


def test_explicit_switch_to_after_sale() -> None:
    a = _candidate(id=1, status="ACTIVE", goal="查订单 A", task_type="sales_order.query", missing_params=())
    b = _candidate(id=2, status="SUSPENDED", goal="分析售后", task_type="after_sale.analysis")
    result = TaskResolver().resolve(
        _request("回到售后", focus_task_id=1, candidates=(a, b), requested_task_id=2)
    )
    assert result.relation == "SWITCH_TASK"
    assert result.business_task_id == 2


def test_retry_uses_original_task_not_focus() -> None:
    old = _candidate(id=3, status="ACTIVE", goal="查订单 A", task_type="sales_order.query", missing_params=())
    current = _candidate(id=8, status="WAITING_INPUT", goal="分析售后")
    result = TaskResolver().resolve(
        _request(
            "查订单 A",
            retry_of_message_id=40,
            retry_source_task_id=3,
            focus_task_id=8,
            candidates=(old, current),
        )
    )
    assert result.relation == "CONTINUE_TASK"
    assert result.business_task_id == 3


def test_retry_legacy_does_not_bind_focus() -> None:
    current = _candidate(id=8, status="WAITING_INPUT", goal="分析售后")
    result = TaskResolver().resolve(
        _request("查订单 A", retry_of_message_id=40, retry_source_task_id=None, focus_task_id=8, candidates=(current,))
    )
    assert result.relation == "NEW_TASK"
    assert result.reason == "retry_legacy_unassigned"


def test_explicit_task_id_must_be_owned() -> None:
    result = TaskResolver().resolve(_request("继续", requested_task_id=99, candidates=(_candidate(),)))
    assert result.relation == "AMBIGUOUS"
    assert result.reason == "explicit_task_not_owned"


def test_cancel_text_does_not_treat_business_cancel_as_task_cancel() -> None:
    waiting = _candidate(status="ACTIVE", missing_params=(), task_type="sales_order.query", goal="查订单")
    result = TaskResolver().resolve(_request("取消刚才的订单查询", focus_task_id=1, candidates=(waiting,)))
    assert result.relation == "CANCEL_TASK"
    result = TaskResolver().resolve(_request("帮我看看如何取消订单申请", focus_task_id=1, candidates=(waiting,)))
    assert result.relation != "CANCEL_TASK"


def test_reopen_completed_task_on_anaphora() -> None:
    done = _candidate(id=4, status="COMPLETED", goal="查订单 SO1", task_type="sales_order.query", missing_params=())
    result = TaskResolver().resolve(_request("它的库存呢", focus_task_id=4, candidates=(done,)))
    assert result.relation == "CONTINUE_TASK"
    assert result.reopen is True


def test_extract_order_and_sku() -> None:
    refs = extract_entities("查 SO2026000004 对应 SKU-A01 库存", source_message_id=9)
    kinds = {item.kind: item.value for item in refs}
    assert kinds["sales_order"] == "SO2026000004"
    assert "SKU" in kinds["sku"]
    assert infer_task_type("查它的库存") == "inventory.query"


def test_history_isolation_excludes_other_task_messages() -> None:
    rows = [
        SimpleNamespace(id=1, role="user", content="查订单 A", status="COMPLETED", protocol_data=None, business_task_id=1),
        SimpleNamespace(id=2, role="assistant", content="订单 A 金额 100", status="COMPLETED", protocol_data=None, business_task_id=1),
        SimpleNamespace(id=3, role="user", content="分析售后", status="COMPLETED", protocol_data=None, business_task_id=2),
        SimpleNamespace(id=4, role="assistant", content="请补充时间", status="COMPLETED", protocol_data=None, business_task_id=2),
    ]
    selected = [row for row in rows if row.business_task_id == 1]
    messages, _trace = sanitize_history(selected)
    texts = [str(item.get("content") or "") for item in messages]
    assert any("订单 A" in text for text in texts)
    assert not any("售后" in text for text in texts)


def test_legacy_history_not_injected_into_new_task() -> None:
    rows = [
        SimpleNamespace(id=1, role="user", content="旧会话闲聊", status="COMPLETED", protocol_data=None, business_task_id=None),
        SimpleNamespace(id=2, role="assistant", content="好的", status="COMPLETED", protocol_data=None, business_task_id=None),
        SimpleNamespace(id=3, role="user", content="查订单", status="COMPLETED", protocol_data=None, business_task_id=9),
    ]
    selected = [row for row in rows if row.business_task_id == 9]
    messages, _trace = sanitize_history(selected)
    assert [item.get("content") for item in messages] == ["查订单"] or messages == []


def test_prepared_context_carries_task_snapshot() -> None:
    prepared = PreparedExecutionContext(
        request_id="r",
        tenant_id=7,
        user_id=11,
        conversation_id=1,
        assistant_message_id=2,
        original_message="查库存",
        business_task_id=44,
        task_version=3,
        task_relation="CONTINUE_TASK",
        inherit_entity_refs=[{"kind": "sales_order", "value": "SO1"}],
    )
    assert prepared.business_task_id == 44
    assert prepared.task_version == 3
    assert "business_task_id" in prepared.diagnostic_log()


def test_message_model_allows_null_business_task() -> None:
    assert "business_task_id" in Message.__table__.c
    assert Message.__table__.c.business_task_id.nullable is True


def test_resume_after_sale_from_task_when_intent_context_belongs_to_other_task() -> None:
    from app.graph.workflow import AgentRuntime
    from app.intent.after_sale import resume_after_sale_from_task

    task = SimpleNamespace(
        task_type="after_sale.analysis",
        status="WAITING_INPUT",
        missing_params=["start_date", "end_date"],
        goal="分析售后",
        origin_message_id=10,
    )
    runtime = AgentRuntime()
    assert resume_after_sale_from_task(task, "最近30天", runtime) is None
    assert "start_date" in runtime.confirmed_inputs
    order_runtime = AgentRuntime()
    assert resume_after_sale_from_task(task, "查询销售订单中金额最大的订单", order_runtime) is None
    assert not order_runtime.confirmed_inputs
