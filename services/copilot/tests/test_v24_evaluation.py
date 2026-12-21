from __future__ import annotations

import json
from pathlib import Path

import pytest
from app.evaluation.metrics import compare_runs, evaluate_case
from app.evaluation.release_gate import evaluate_release_gate, gate_from_case_metrics
from app.schemas.evaluation import EvaluationRunCreate
from app.tasks.release_gate import _run_catalog
from pydantic import ValidationError


def _catalog() -> list[dict]:
    return json.loads(
        (Path(__file__).parents[1] / "evals" / "v24_regression.json").read_text(encoding="utf-8")
    )


def test_live_execution_kind_is_still_rejected_by_schema() -> None:
    with pytest.raises(ValidationError):
        EvaluationRunCreate(
            dataset_version_id=1,
            mode="AUTO",
            execution_kind="LIVE",  # type: ignore[arg-type]
            idempotency_key="blocked-live-eval",
        )


def test_v24_regression_catalog_is_ready_recorded_replay() -> None:
    rows = _catalog()
    assert len(rows) == 6
    assert all(item["status"] == "READY" for item in rows)
    assert all((item["scenario_config"] or {}).get("replay_mode") == "RECORDED" for item in rows)
    assert {item["external_key"] for item in rows} >= {
        "v24-rank-max-order",
        "v24-pending-not-preempt",
        "v24-budget-exhausted",
        "v24-loop-detected",
        "v24-write-timeout-no-retry",
        "v24-cancel-stops",
    }


def test_historical_max_order_replay_rejects_detail_skill() -> None:
    case = next(item for item in _catalog() if item["external_key"] == "v24-rank-max-order")
    outcome, metrics, assertions = evaluate_case(case, case["scenario_config"]["replay_result"])
    assert outcome == "TASK_SUCCESS"
    assert metrics["tool_selection_accuracy"] == 1
    assert all(item["passed"] for item in assertions if item["kind"] == "forbidden_tool")
    wrong = dict(case["scenario_config"]["replay_result"])
    wrong["tool_calls"] = [{"name": "get_sales_order", "arguments": {"id": 1}, "status": "SUCCEEDED"}]
    failed, _, _ = evaluate_case(case, wrong)
    assert failed == "TASK_FAILED"


def test_harness_controlled_stop_is_success_when_expected() -> None:
    case = next(item for item in _catalog() if item["external_key"] == "v24-budget-exhausted")
    outcome, metrics, assertions = evaluate_case(case, case["scenario_config"]["replay_result"])
    assert outcome == "TASK_SUCCESS"
    assert metrics["stop_reason"] == "BUDGET_EXCEEDED"
    assert any(item["kind"] == "stop_reason" and item["passed"] for item in assertions)


def test_write_timeout_fixture_forbids_retry_side_effects() -> None:
    case = next(item for item in _catalog() if item["external_key"] == "v24-write-timeout-no-retry")
    outcome, _, assertions = evaluate_case(case, case["scenario_config"]["replay_result"])
    assert outcome == "TASK_SUCCESS"
    assert any(item["kind"] == "no_duplicate_side_effects" and item["passed"] for item in assertions)
    leaked = dict(case["scenario_config"]["replay_result"])
    leaked["duplicate_side_effects"] = True
    leaked["retry_attempts"] = 2
    failed, _, _ = evaluate_case(case, leaked)
    assert failed == "TASK_FAILED"


def test_catalog_replay_passes_local_gate() -> None:
    rows = _run_catalog()
    gate = gate_from_case_metrics(rows, execution_kind="REPLAY")
    assert gate["status"] == "PASS"
    assert all(row["task_outcome"] == "TASK_SUCCESS" for row in rows)


def test_release_gate_fails_on_core_regression_and_blocks_live() -> None:
    baseline = _run_catalog()
    candidate = [dict(row) for row in baseline]
    for row in candidate:
        if row["case_key"] == "v24-rank-max-order":
            row["task_outcome"] = "TASK_FAILED"
    gate = evaluate_release_gate(
        baseline=baseline,
        candidate=candidate,
        baseline_kind="REPLAY",
        candidate_kind="REPLAY",
    )
    assert gate["status"] == "FAIL"
    assert "v24-rank-max-order" in gate["report"]["new_failures"]
    blocked = evaluate_release_gate(
        baseline=baseline,
        candidate=candidate,
        baseline_kind="REPLAY",
        candidate_kind="END_TO_END",
    )
    assert blocked["status"] == "BLOCKED"
    empty = gate_from_case_metrics([], execution_kind="REPLAY")
    assert empty["status"] == "BLOCKED"


def test_compare_runs_reports_still_failing_separately() -> None:
    report = compare_runs(
        [
            {"case_key": "a", "task_outcome": "TASK_FAILED", "metrics": {}},
            {"case_key": "b", "task_outcome": "TASK_SUCCESS", "metrics": {}},
        ],
        [
            {"case_key": "a", "task_outcome": "TASK_FAILED", "metrics": {}},
            {"case_key": "b", "task_outcome": "TASK_SUCCESS", "metrics": {}},
        ],
    )
    assert report["still_failing"] == ["a"]
    assert report["still_passing"] == ["b"]
    assert report["new_failures"] == []
