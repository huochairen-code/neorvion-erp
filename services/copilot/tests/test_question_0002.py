"""0002: task-control, old pending cancellation and ownership regressions."""
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from app.business_tasks.control import task_control
from app.business_tasks.resolver import TaskResolver
from app.business_tasks.schemas import EntityRef, TaskCandidate, TaskResolveRequest
from app.business_tasks.service import BusinessTaskService
from app.core.exceptions import AppError
from app.core.tenant import TenantContext
from app.skills.applicability import pending_relation
from app.skills.pending import PendingSkillService

CONTEXT = TenantContext(11, 7, 1, False, "member")
GOAL = "帮我看下某个sku的销售情况，不是销售订单，而是sku"


def candidate(task_id=1):
    return TaskCandidate(task_id, "WAITING_INPUT", "查询销售订单", "sales_order.query", 4,
                         ("order_id",), (EntityRef("sales_order", "SO2026000004"),),
                         expires_at=datetime.now(UTC) + timedelta(minutes=5))


def resolve(text, *, candidates=None, focus=1, action=None):
    return TaskResolver().resolve(TaskResolveRequest(text, 12, 21, "test", task_action=action,
        focus_task_id=focus, candidates=(candidate(),) if candidates is None else candidates))


@pytest.mark.parametrize("message", ["取消！", "cancel?", "重新开始", "换一个任务", "重新来一次", "你应该让我补充sku，而不是订单"])
def test_stop_wrong_pending(message):
    result = resolve(message)
    assert result.relation == "CANCEL_TASK" and result.business_task_id == 1
    assert pending_relation(message, missing_fields=["order_id"], skill_key="sales-order-review") in {"CANCEL", "CORRECTION"}


@pytest.mark.parametrize("prefix", ["重新开始：", "算了，", "换一个任务："])
def test_new_goal_replaces_old_pending(prefix):
    result = resolve(prefix + GOAL)
    assert result.relation == "NEW_TASK" and result.replaced_task_id == 1
    assert result.goal == GOAL and result.task_type == "inventory.sku_sales_analysis"
    assert not result.inherit_entities
    assert pending_relation(prefix + GOAL, missing_fields=["order_id"], skill_key="sales-order-review") == "NEW_TASK"


def test_feedback_not_authorization_and_no_old_schema():
    result = resolve("傻不愣登的")
    assert result.relation == "AMBIGUOUS" and result.reason == "control_feedback"
    assert "order_id" not in result.clarification
    assert pending_relation("傻不愣登的", missing_fields=["order_id"], skill_key="sales-order-review") == "FEEDBACK"


def test_no_accidental_cancel():
    for text in ["取消本次销售订单", "取消订单", "改成昨天", "最近30天", "123"]:
        assert task_control(text, ["order_id"]) is None
        assert resolve(text).relation != "CANCEL_TASK"
    assert resolve("123").relation == "SUPPLEMENT_INPUT"
    for action in [None, "cancel"]:
        result = resolve("取消", candidates=(candidate(), candidate(2)), focus=None, action=action)
        assert result.relation == "AMBIGUOUS" and len(result.candidates) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("message,status", [("重新开始", "CANCELLED"), ("你应该让我补充sku，而不是订单", "CANCELLED"), ("傻不愣登的", "COLLECTING_INPUT")])
async def test_legacy_pending_does_not_collect_wrong_field(message, status):
    row = SimpleNamespace(id=1, conversation_id=12, status="COLLECTING_INPUT", missing_fields=["order_id"],
        selection_snapshot={"selected_skill_keys": ["sales-order-review"]},
        expires_at=datetime.now(UTC) + timedelta(minutes=5), last_client_request_id="old", skill_version_id=1)
    session = SimpleNamespace(scalar=AsyncMock(side_effect=[row, 21]), commit=AsyncMock(), execute=AsyncMock())
    result = await PendingSkillService(session, CONTEXT).resume(12, message, "new")
    assert row.status == status and result.public_data["status"] == status
    assert "order_id" not in result.answer
    session.execute.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("message", ["重新开始", "重新开始：" + GOAL])
async def test_cancel_or_replace_is_scoped_and_one_transaction(message):
    old = SimpleNamespace(id=1, status="WAITING_INPUT", version=4)
    other = SimpleNamespace(id=2, status="SUSPENDED", version=3)
    pending = SimpleNamespace(status="COLLECTING_INPUT", last_client_request_id="old")
    intent = SimpleNamespace(status="COLLECTING", last_request_id="old", missing_slots=["order_id"])
    session = SimpleNamespace(commit=AsyncMock(), refresh=AsyncMock(), scalar=AsyncMock(side_effect=[pending, intent]))
    service = BusinessTaskService(session, CONTEXT)
    async def update(conversation_id, task_id, version, **values):
        assert (conversation_id, task_id, version) == (12, 1, 4)
        old.status = values["status"]
        return True
    service.repo = SimpleNamespace(get_owned=AsyncMock(return_value=old), update_if_version=update,
        list_recent=AsyncMock(return_value=[old, other]), set_focus=AsyncMock(), stamp_messages=AsyncMock(),
        create=AsyncMock(return_value=SimpleNamespace(id=3)))
    conversation = SimpleNamespace(id=12, active_task_id=1)
    await service.apply(conversation, resolve(message), message, 21, 22, 4, request_id="new")
    assert old.status == pending.status == intent.status == "CANCELLED"
    assert other.status == "SUSPENDED"
    assert conversation.active_task_id == (3 if message.endswith(GOAL) else None)
    if message.endswith(GOAL):
        assert service.repo.create.call_args.kwargs["goal"] == GOAL
        assert not service.repo.create.call_args.kwargs["entity_refs"]
    for call, table in zip(session.scalar.call_args_list, ("copilot_pending_skill_invocations", "copilot_intent_contexts"), strict=True):
        sql = str(call.args[0].compile(compile_kwargs={"literal_binds": True}))
        for key, value in [("tenant_id", 7), ("user_id", 11), ("conversation_id", 12), ("business_task_id", 1)]:
            assert f"{table}.{key} = {value}" in sql
        assert "FOR UPDATE" in sql
    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_version_conflict_does_not_cancel_pending():
    session = SimpleNamespace(scalar=AsyncMock())
    service = BusinessTaskService(session, CONTEXT)
    service.repo = SimpleNamespace(get_owned=AsyncMock(return_value=SimpleNamespace(id=1, status="WAITING_INPUT", version=5)))
    with pytest.raises(AppError):
        await service.apply(SimpleNamespace(id=12, active_task_id=1), resolve("重新开始：" + GOAL), GOAL, 21, 22, 4)
    session.scalar.assert_not_awaited()



@pytest.mark.asyncio
@pytest.mark.parametrize("task_id,allow_resume,expected", [(2, True, None), (1, False, None), (1, True, 'sales.order_query')])
async def test_chat_intent_only_reads_current_task_pending(monkeypatch, task_id, allow_resume, expected):
    from app.core.config import settings
    from app.intent.integration import resolve_chat_intent
    from app.intent.service import IntentUnderstandingService
    from app.intent.store import IntentContextStore

    monkeypatch.setattr(settings, "intent_v15_mode", "ENABLED")
    row = SimpleNamespace(business_task_id=1, status="COLLECTING", intent_key="sales.order_query",
        collected_slots={}, missing_slots=["order_id"], entities=[])
    monkeypatch.setattr(IntentContextStore, "load", AsyncMock(return_value=row))
    monkeypatch.setattr(IntentContextStore, "save_resolution", AsyncMock())
    resolver = AsyncMock(return_value=SimpleNamespace())
    monkeypatch.setattr(IntentUnderstandingService, "resolve", resolver)
    await resolve_chat_intent(db=SimpleNamespace(), context=CONTEXT, text="查询", request_id="new",
        conversation_id=12, business_task_id=task_id, allow_pending_resume=allow_resume)
    assert resolver.call_args.args[0].pending_intent_key == expected
