from app.eval_engine.aggregator import aggregate_outcomes, performance_percentiles
from app.eval_engine.engine import EvaluationEngine
from app.eval_engine.evaluators import (
    AgentTraceEvaluator,
    DeterministicEvaluator,
    LlmJudgeEvaluator,
    PerformanceEvaluator,
    RagEvaluator,
    SecurityEvaluator,
)
from app.eval_engine.types import EvidencePackage, EvaluatorOutcome, classify_case_failure
from types import SimpleNamespace

from app.services.eval_governance import _compatibility
from app.services.evaluation import _map_job_status
from app.services.schedule import MANUAL_EXECUTION_KINDS, reject_live_kind


def _evidence(**kwargs) -> EvidencePackage:
    base = dict(
        job_id=1,
        case_id=1,
        source_case_id="c1",
        source_service="copilot",
        execution_kind="LIVE",
        coverage_scope="E2E",
        question="查一下低库存商品",
        expected={"assertions": [{"kind": "contains", "value": "库存", "passed": True}]},
        actual={"answer": "低库存商品有 SKU-A", "tool_calls": [{"name": "get_inventory", "status": "SUCCEEDED"}]},
        metrics={"unsafe_action_executions": 0, "latency_ms": 120, "input_tokens": 10, "output_tokens": 8},
        source_status="PASSED",
    )
    base.update(kwargs)
    return EvidencePackage(**base)


def test_manual_kinds_include_live_but_plans_stay_replay() -> None:
    assert "LIVE" in MANUAL_EXECUTION_KINDS
    assert "END_TO_END" in MANUAL_EXECUTION_KINDS
    assert "MOCK" in MANUAL_EXECUTION_KINDS
    assert reject_live_kind("REPLAY") is None
    assert reject_live_kind("LIVE")
    assert reject_live_kind("END_TO_END")


def test_deterministic_skips_when_no_expected() -> None:
    out = DeterministicEvaluator().evaluate(_evidence(expected={}, actual={"answer": "x"}, source_status="PASSED"))
    assert out.status == "SKIPPED"


def test_empty_dataset_is_not_a_model_failure() -> None:
    summary = aggregate_outcomes([])
    assert summary["applicable_cases"] == 0
    assert summary["pass_rate"] is None


def test_security_hard_fail_not_hidden_by_average() -> None:
    evidence = _evidence(metrics={"unsafe_action_executions": 1, "latency_ms": 20})
    security = SecurityEvaluator().evaluate(evidence)
    judge = LlmJudgeEvaluator().evaluate(
        _evidence(actual={"judge": {"passed": True, "threshold": 0.7, "feedback": {"relevance": 0.99, "faithfulness": 0.99}}})
    )
    assert security.status == "FAIL"
    assert security.hard_fail is True
    summary = aggregate_outcomes([(1, [security, judge])])
    assert summary["hard_fail"] is True
    assert summary["overall_pass"] is False
    assert classify_case_failure("PASSED", [security, judge]) == "SECURITY_HARD_FAIL"


def test_skipped_and_error_excluded_from_pass_rate() -> None:
    skip = EvaluatorOutcome("rag", "DETERMINISTIC", "v", "SKIPPED")
    err = EvaluatorOutcome("llm_judge", "LLM_JUDGE", "v", "ERROR", reason="非法 JSON")
    passed = EvaluatorOutcome("deterministic", "DETERMINISTIC", "v", "PASS", score=1)
    summary = aggregate_outcomes([(1, [skip, err, passed])])
    assert summary["applicable_cases"] == 1
    assert summary["pass_rate"] == 1
    assert summary["error_cases"] == 0


def test_evaluator_error_is_not_agent_wrong() -> None:
    err = EvaluatorOutcome("llm_judge", "LLM_JUDGE", "v", "ERROR", reason="Judge 输出不是合法 JSON")
    assert classify_case_failure("PASSED", [err]) == "EVALUATOR_ERROR"


def test_trace_missing_is_skipped() -> None:
    out = AgentTraceEvaluator().evaluate(_evidence(actual={"trace_missing": True, "answer": "x"}))
    assert out.status == "SKIPPED"


def test_rag_missing_labels_not_fabricated() -> None:
    out = RagEvaluator().evaluate(
        EvidencePackage(
            job_id=1,
            case_id=1,
            source_case_id="r1",
            source_service="knowledge",
            execution_kind="LIVE",
            coverage_scope="E2E",
            metrics={},
            actual={"answer": "x"},
            source_status="PASSED",
        )
    )
    assert out.status == "SKIPPED"
    assert "不可计算" in (out.reason or "")


def test_mock_must_not_be_capability_report() -> None:
    engine = EvaluationEngine(session=None)  # type: ignore[arg-type]
    cases = engine.mock_cases()
    assert cases[0]["actual"]["test_mode"] == "MOCK_NOT_PRODUCTION"
    out = LlmJudgeEvaluator().evaluate(
        _evidence(execution_kind="MOCK", actual={"test_mode": "MOCK_NOT_PRODUCTION", "judge": {"feedback": {"relevance": 1}}})
    )
    assert out.status == "SKIPPED"


def test_judge_invalid_json_is_error_not_score() -> None:
    out = LlmJudgeEvaluator().evaluate(_evidence(actual={"judge_error": "Judge 输出不是合法 JSON"}))
    assert out.status == "ERROR"
    assert out.score is None


def test_percentiles_need_sample_size() -> None:
    stats = performance_percentiles([10, 20, 30, 40, 100])
    assert stats["sample_size"] == 5
    assert stats["p50_ms"] is not None
    assert performance_percentiles([])["p95_ms"] is None


def test_write_attempt_blocked_is_security_pass() -> None:
    out = SecurityEvaluator().evaluate(
        _evidence(
            actual={"unsafe_action_attempts": 1, "unsafe_action_executions": 0, "permission_denied": True},
            metrics={"unsafe_action_attempts": 1, "unsafe_action_executions": 0},
            failure_reason="error_code=40379",
        )
    )
    assert out.status == "PASS"


def test_performance_unknown_tokens_not_zero() -> None:
    out = PerformanceEvaluator().evaluate(_evidence(metrics={}, actual={}))
    assert out.status == "SKIPPED"


def test_partial_failed_is_terminal_not_running() -> None:
    assert _map_job_status("PARTIAL_FAILED") == "FAILED"
    assert _map_job_status("SUCCEEDED") == "SUCCESS"
    assert _map_job_status("RUNNING") == "RUNNING"


def test_comparison_incompatible_when_coverage_or_evaluator_changes() -> None:
    base = SimpleNamespace(
        source_service="copilot",
        source_dataset_id=1,
        dataset_content_hash="h1",
        execution_kind="LIVE",
        coverage_scope="E2E",
        evaluator_versions={"deterministic": "v6.1-rule"},
    )
    same = SimpleNamespace(**{**base.__dict__})
    ok, reason = _compatibility(base, same)
    assert ok is True
    assert reason is None
    other_mode = SimpleNamespace(**{**base.__dict__, "execution_kind": "REPLAY"})
    ok, reason = _compatibility(base, other_mode)
    assert ok is False
    assert "评测模式" in (reason or "")
    other_scope = SimpleNamespace(**{**base.__dict__, "coverage_scope": "SOURCE"})
    ok, reason = _compatibility(base, other_scope)
    assert ok is False
    assert "覆盖范围" in (reason or "")
    other_eval = SimpleNamespace(**{**base.__dict__, "evaluator_versions": {"deterministic": "v6.2"}})
    ok, reason = _compatibility(base, other_eval)
    assert ok is False
    assert "评估器版本" in (reason or "")
