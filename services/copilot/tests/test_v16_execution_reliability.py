from __future__ import annotations

import inspect
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from app.api.v1.conversations import router, subscribe_conversation_message, _sse_chunk_is_terminal
from app.core.tenant import TenantContext
from app.execution.context import PreparedExecutionContext, apply_constraint_intersection, capture_prepared_context
from app.graph.workflow import AgentRuntime
from app.services.chat_reconcile import settle_running_message
from app.services.history_context import sanitize_history
from app.services.persistent_chat import PersistentChatService
from app.tools.executor import ToolRuntime
from fastapi.routing import APIRoute


def _auth():
    context = TenantContext(
        user_id=11,
        tenant_id=7,
        member_id=117,
        is_owner=False,
        role="OPERATOR",
        role_codes=("OPERATOR",),
        permission_codes=frozenset({"copilot:use"}),
        token_jti="jti",
        token_version=0,
        authz_version=1,
    )
    return SimpleNamespace(
        context=context,
        request_id="req-1",
        skill_mode="AUTO",
        skill_key=None,
        user_message="最近30days",
        access_token="secret-token",
    )


def _runtime(*, tools: frozenset[str] | None = None) -> AgentRuntime:
    return AgentRuntime(
        tools=ToolRuntime(
            tenant=_auth().context,
            access_token="secret-token",
            erp_audience_authorized=True,
            allowed_tools=tools,
        ),
        effective_task="分析近期售后情况\n当前任务已确认的时间参数：created_from=x",
        max_model_calls=4,
        agent_name="sales_agent",
        preflight_events=[{"event": "tool_end", "data": {"name": "list_sales_orders"}}],
    )


@pytest.mark.asyncio
async def test_ensure_live_run_drops_foreign_request_hub() -> None:
    from app.services.chat_run import ChatLiveRun, ChatRunAuth, ensure_live_run, hub

    old = ChatLiveRun(
        tenant_id=7, user_id=11, conversation_id=1, message_id=90, request_id="old-req"
    )
    hub.register(old)
    turn = SimpleNamespace(conversation_id=1, message_id=90, request_id="new-req")
    auth = ChatRunAuth(
        context=_auth().context,
        access_token="secret-token",
        jwt_audiences=frozenset(),
        request_id="new-req",
        skill_mode="AUTO",
        skill_key=None,
        user_message="哪个销售订单金额最大？",
    )
    live = await ensure_live_run(turn, auth)
    assert live is not old
    assert live.request_id == "new-req"
    assert old.cancel.is_set()
    assert hub.get(7, 90) is live
    live.close()


def test_start_persistent_run_does_not_accept_bound_runtime() -> None:
    from app.services.chat_run import start_persistent_run

    names = inspect.signature(start_persistent_run).parameters
    assert "bound_runtime" not in names
    assert "prepared_context" in names


def test_events_http_no_longer_requires_chunk_query(client) -> None:
    response = client.get("/api/v1/conversations/1/messages/1/events")
    assert response.status_code != 422
    assert "chunk" not in (response.json() or {})


def test_events_route_binds_subscribe_handler() -> None:
    route = next(
        item
        for item in router.routes
        if isinstance(item, APIRoute) and item.path.endswith("/messages/{message_id}/events")
    )
    assert route.endpoint is subscribe_conversation_message
    assert route.endpoint is not _sse_chunk_is_terminal
    names = {item.name for item in route.dependant.dependencies}
    assert "context" in names or any("CopilotContext" in str(item) or "context" in str(item) for item in route.dependant.dependencies)
    query_names = {item.name for item in route.dependant.query_params}
    assert "after" in query_names
    assert "chunk" not in query_names


def test_prepared_context_does_not_serialize_secrets_or_sessions() -> None:
    runtime = _runtime(tools=frozenset({"list_after_sales", "get_inventory"}))
    turn = SimpleNamespace(conversation_id=3, message_id=90, client_request_id="cid")
    prepared = capture_prepared_context(
        turn=turn,
        auth=_auth(),
        runtime=runtime,
        skill_session=None,
        intent_resolution=None,
        original_message="最近30days",
    )
    dumped = prepared.model_dump()
    assert "secret-token" not in str(dumped)
    assert prepared.effective_task and "created_from" in prepared.effective_task
    assert prepared.skill_kind == "none"
    assert prepared.allowed_tools == ["get_inventory", "list_after_sales"]
    rebuilt = AgentRuntime(
        tools=ToolRuntime(
            tenant=_auth().context,
            access_token="new-token",
            erp_audience_authorized=True,
            allowed_tools=frozenset({"list_after_sales", "get_sales_order", "get_inventory"}),
        )
    )
    apply_constraint_intersection(rebuilt, prepared)
    assert rebuilt.effective_task == prepared.effective_task
    assert rebuilt.tools.allowed_tools == frozenset({"list_after_sales", "get_inventory"})
    assert rebuilt.max_model_calls == 4
    assert rebuilt.preflight_events == prepared.preflight_events


def test_prepared_tools_cannot_expand_current_governance() -> None:
    prepared = PreparedExecutionContext(
        request_id="r",
        tenant_id=7,
        user_id=11,
        conversation_id=1,
        assistant_message_id=2,
        original_message="查库存",
        allowed_tools=["get_inventory", "delete_order"],
    )
    runtime = AgentRuntime(
        tools=ToolRuntime(
            tenant=_auth().context,
            access_token="t",
            erp_audience_authorized=True,
            allowed_tools=frozenset({"get_inventory"}),
        )
    )
    apply_constraint_intersection(runtime, prepared)
    assert runtime.tools.allowed_tools == frozenset({"get_inventory"})


def test_history_wraps_tool_results_and_keeps_pairs() -> None:
    protocol = [
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "get_inventory", "arguments": "{}"}}],
        },
        {"role": "tool", "tool_call_id": "c1", "content": "库存 1000"},
        {"role": "assistant", "content": "昨天库存 1000"},
    ]
    rows = [
        SimpleNamespace(id=1, role="user", content="查库存", status="COMPLETED", protocol_data=None),
        SimpleNamespace(id=2, role="assistant", content="昨天库存 1000", status="COMPLETED", protocol_data=protocol),
    ]
    history = PersistentChatService._build_history(rows)
    assert [item["role"] for item in history] == ["user", "assistant", "tool", "assistant"]
    assert history[2]["tool_call_id"] == "c1"
    assert "historical_observation" in str(history[2]["content"])
    assert "不得" in str(history[2]["content"]) or "不是当前实时数据" in str(history[2]["content"])


def test_history_drops_unauthorized_knowledge_turn() -> None:
    rows = [
        SimpleNamespace(id=1, role="user", content="制度是什么", status="COMPLETED", protocol_data=None),
        SimpleNamespace(
            id=2,
            role="assistant",
            content="根据知识库，保密条款是……",
            status="COMPLETED",
            protocol_data=[{"role": "assistant", "content": "根据知识库，保密条款是……"}],
        ),
    ]
    messages, trace = sanitize_history(rows, knowledge_message_ids={2})
    assert messages[0]["role"] == "user"
    assert "保密条款" not in str(messages)
    assert trace["excluded_reasons"][0]["reason"] == "knowledge_unauthorized"


@pytest.mark.asyncio
async def test_preflight_without_agent_run_is_alive_when_lease_exists(monkeypatch) -> None:
    message = SimpleNamespace(
        id=77,
        tenant_id=7,
        role="assistant",
        status="RUNNING",
        created_at=datetime.now(UTC),
    )
    session = SimpleNamespace(scalar=AsyncMock(return_value=None), commit=AsyncMock())
    monkeypatch.setattr("app.services.chat_reconcile.hub.is_live", lambda *_args: False)
    monkeypatch.setattr(
        "app.services.chat_reconcile.execution_claimed", AsyncMock(return_value=True)
    )
    result, kind, reason = await settle_running_message(session, message)
    assert kind == "unknown"
    assert reason == "preflight_active"
    assert result.status == "RUNNING"
    session.commit.assert_not_called()


@pytest.mark.asyncio
async def test_redis_unavailable_does_not_look_like_dead_worker() -> None:
    from app.services.chat_run import execution_claimed

    run = SimpleNamespace(lease_until=None, status="RUNNING")
    from unittest.mock import patch

    with patch("app.services.chat_run.probe_lease", AsyncMock(return_value="unavailable")):
        with patch("app.services.chat_run.hub.is_live", return_value=False):
            assert await execution_claimed(7, 90, run) is True


@pytest.mark.asyncio
async def test_expired_postgres_lease_and_missing_redis_is_dead() -> None:
    from app.services.chat_run import execution_claimed

    run = SimpleNamespace(lease_until=datetime(2020, 1, 1, tzinfo=UTC), status="RUNNING")
    from unittest.mock import patch

    with patch("app.services.chat_run.probe_lease", AsyncMock(return_value="missing")):
        with patch("app.services.chat_run.hub.is_live", return_value=False):
            assert await execution_claimed(7, 90, run) is False


@pytest.mark.asyncio
async def test_touch_lease_refuses_foreign_owner(monkeypatch) -> None:
    from app.services.chat_run import ChatLiveRun, touch_lease

    async def stolen(*_args, **_kwargs):
        return 0

    monkeypatch.setattr(
        "app.services.chat_run.async_redis",
        lambda: SimpleNamespace(eval=stolen),
    )
    live = ChatLiveRun(tenant_id=7, user_id=11, conversation_id=1, message_id=9, request_id="req")
    assert await touch_lease(live) is False


@pytest.mark.asyncio
async def test_touch_lease_redis_down_falls_back_to_postgres_path(monkeypatch) -> None:
    from redis.exceptions import RedisError
    from app.services.chat_run import ChatLiveRun, touch_lease

    async def boom(*_args, **_kwargs):
        raise RedisError("down")

    monkeypatch.setattr(
        "app.services.chat_run.async_redis",
        lambda: SimpleNamespace(eval=boom),
    )
    live = ChatLiveRun(tenant_id=7, user_id=11, conversation_id=1, message_id=9, request_id="req")
    assert await touch_lease(live) is True


def test_prepared_context_copies_confirmed_inputs_and_source_messages() -> None:
    runtime = _runtime()
    runtime.confirmed_inputs = {"start_date": "2026-11-15", "end_date": "2026-12-14"}
    runtime.source_message_ids = [230]
    turn = SimpleNamespace(conversation_id=3, message_id=90, client_request_id="cid")
    prepared = capture_prepared_context(
        turn=turn,
        auth=_auth(),
        runtime=runtime,
        skill_session=None,
        intent_resolution=None,
        original_message="最近30days",
    )
    assert prepared.confirmed_inputs["start_date"] == "2026-11-15"
    assert prepared.source_message_ids == [230]
    rebuilt = AgentRuntime(
        tools=ToolRuntime(
            tenant=_auth().context,
            access_token="new-token",
            erp_audience_authorized=True,
            allowed_tools=frozenset({"list_after_sales"}),
        )
    )
    apply_constraint_intersection(rebuilt, prepared)
    assert rebuilt.effective_task == prepared.effective_task
    assert rebuilt.confirmed_inputs["end_date"] == "2026-12-14"
    assert rebuilt.source_message_ids == [230]


def test_retry_cutoff_is_captured_on_prepared_context() -> None:
    from app.execution.context import capture_prepared_context

    turn = SimpleNamespace(
        conversation_id=3,
        message_id=90,
        client_request_id="cid",
        history_cutoff_message_id=44,
    )
    prepared = capture_prepared_context(
        turn=turn,
        auth=_auth(),
        runtime=_runtime(),
        skill_session=None,
        intent_resolution=None,
        original_message="哪个销售订单金额最大？",
        history_cutoff_message_id=44,
    )
    assert prepared.history_cutoff_message_id == 44
    assert prepared.intent_resolution is None


@pytest.mark.asyncio
async def test_real_redis_lease_cas_keeps_foreign_owner() -> None:
    """真实 Redis：本 Worker 可写入租约，不得覆盖其他 instance_id。"""
    import json

    from redis.exceptions import RedisError
    from app.services.chat_run import ChatLiveRun, _lease_key, async_redis, probe_lease, touch_lease

    live = ChatLiveRun(tenant_id=7, user_id=11, conversation_id=1, message_id=910016001, request_id="v16-cas")
    key = _lease_key(7, 910016001)
    redis = async_redis()
    try:
        await redis.ping()
    except (RedisError, OSError, TimeoutError) as exc:
        pytest.skip(f"Redis 不可用，跳过真实租约测试: {exc}")
    try:
        await redis.delete(key)
        assert await probe_lease(7, 910016001) == "missing"
        assert await touch_lease(live) is True
        assert await probe_lease(7, 910016001) == "alive"
        await redis.set(key, json.dumps({"instance_id": "other-worker:ffff", "phase": "running"}))
        assert await touch_lease(live) is False
        assert "other-worker:ffff" in (await redis.get(key) or "")
    finally:
        await redis.delete(key)
