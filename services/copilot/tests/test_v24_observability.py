from __future__ import annotations

from types import SimpleNamespace

from app.evaluation.replay_snapshot import build_eval_case_from_run
from app.harness.events import correlate_event, to_execution_event
from app.harness.observability import (
    classify_failure,
    correlation_fields,
    merge_usage,
    reconstruct_spans,
    safe_usage_view,
)


def test_run_id_is_not_forced_to_equal_trace_id() -> None:
    fields = correlation_fields(request_id="req-9", run_id=90, agent_run_id=3, attempt_id=2)
    assert fields["trace_id"] == "req-9"
    assert fields["run_id"] == 90
    assert fields["agent_run_id"] == 3
    assert fields["attempt_id"] == 2
    assert fields["span_id"] == "agent:3"
    # 业务 run_id 不得被改写成 OTel trace_id。未启用 Tracer 时不应伪造 otel_trace_id。
    assert fields.get("otel_trace_id") not in {"90", "req-9", fields["span_id"]}


def test_correlate_event_adds_v24_fields_without_overwriting() -> None:
    payload = correlate_event(
        "tool_end",
        {"name": "list_sales_orders", "trace_id": "keep-me", "access_token": "secret"},
        conversation_id=1,
        message_id=8,
        request_id="req-a",
        tenant_id=7,
        actor_id=11,
        attempt_id=1,
        agent_run_id=44,
        execution_source="CHAT",
    )
    assert payload["trace_id"] == "keep-me"
    assert payload["run_id"] == 8
    assert payload["tenant_id"] == 7
    assert payload["actor_id"] == 11
    assert payload["service_name"] == "copilot"
    assert "access_token" not in payload
    event = to_execution_event("done", payload, request_id="req-a", message_id=8, agent_run_id=44)
    assert event.trace_id == "keep-me"
    assert event.run_id == 8
    assert event.agent_run_id == 44


def test_heartbeat_merge_keeps_spans() -> None:
    merged = merge_usage(
        {"spans": [{"span_id": "request:1", "operation_name": "request.receive"}], "model_calls": 1},
        {"model_calls": 2, "stop_reason": "BUDGET_EXCEEDED"},
    )
    assert merged["model_calls"] == 2
    assert merged["spans"][0]["span_id"] == "request:1"
    assert merged["stop_reason"] == "BUDGET_EXCEEDED"


def test_reconstruct_spans_covers_run_model_tool_and_harness() -> None:
    run = SimpleNamespace(
        id=5,
        request_id="req-1",
        status="FAILED",
        started_at=None,
        completed_at=None,
        total_duration_ms=12,
        error_code=429,
        route_reason="single",
        graph_type="SINGLE_AGENT",
        execution_attempt=1,
        message_id=9,
        conversation_id=2,
        business_task_id=3,
        usage={"stop_reason": "BUDGET_EXCEEDED", "execution_source": "CHAT"},
    )
    spans = reconstruct_spans(
        agent_run=run,
        tasks=[
            SimpleNamespace(
                id=1,
                agent_name="sales",
                task_id="t1",
                status="SUCCEEDED",
                started_at=None,
                completed_at=None,
                duration_ms=4,
                input_summary="查订单",
                output_summary="完成",
                error_code=None,
            )
        ],
        model_calls=[
            SimpleNamespace(
                id=1,
                model_call_id="m1",
                agent_task_id=None,
                model_name="mock",
                model_provider="mock",
                status="SUCCEEDED",
                started_at=None,
                completed_at=None,
                duration_ms=3,
                error_code=None,
                input_tokens=10,
                output_tokens=4,
            )
        ],
        tool_runs=[
            SimpleNamespace(
                id=1,
                tool_call_id="c1",
                agent_task_id=None,
                tool_name="list_sales_orders",
                status="SUCCEEDED",
                created_at=None,
                completed_at=None,
                duration_ms=2,
                input_summary="sort",
                output_summary="ok",
                error_code=None,
            )
        ],
    )
    names = {item["operation_name"] for item in spans}
    assert "agent.run" in names
    assert "agent.sales" in names
    assert "model.call" in names
    assert "tool.list_sales_orders" in names
    assert "harness.budget_exceeded" in names
    assert classify_failure(status="FAILED", error_code=429, stop_reason="BUDGET_EXCEEDED") == "HARNESS_CONTROL"
    assert classify_failure(status="FAILED", error_code=40372, stop_reason=None) == "PERMISSION_DENIED"
    view = safe_usage_view(run.usage)
    assert "stop_reason" in view


def test_from_run_snapshot_is_redacted_and_needs_review() -> None:
    run = SimpleNamespace(
        id=12,
        request_id="req-x",
        message_id=33,
        status="SUCCEEDED",
        total_duration_ms=40,
        usage={"stop_reason": None, "execution_source": "CHAT"},
    )
    tool = SimpleNamespace(
        tool_name="list_sales_orders",
        status="SUCCEEDED",
        duration_ms=9,
        input_summary="Bearer abc.token",
        output_summary="ok",
        error_code=None,
    )
    case = build_eval_case_from_run(
        agent_run=run,
        user_message="查询金额最大订单 access_token=secret",
        assistant_message="金额最大订单是夹具单",
        tool_runs=[tool],
        evidences=[],
        model_calls=[],
        external_key="from-12",
    )
    assert case["status"] == "NEEDS_REVIEW"
    assert case["user_input"] == "[redacted]"
    assert "secret" not in str(case["scenario_config"])
    assert case["scenario_config"]["source_agent_run_id"] == 12
    assert case["scenario_config"]["replay_result"]["tool_calls"][0]["input_summary"] == "[redacted]"
