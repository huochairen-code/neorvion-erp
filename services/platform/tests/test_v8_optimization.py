from app.services.ci_gate import _artifact_mismatch, ci_status
from app.services.failure_taxonomy import (
    auto_eligible_for_sample,
    classify_failure,
    similar_fingerprint,
)
from app.services.fix_lifecycle import (
    can_transition_fix,
    insufficient_resolve,
    verification_class_for,
    verification_evidence_ok,
)
from app.services.quality_gate import EXAMPLE_RELEASE_RULES, evaluate_gate
from app.services.schedule import trigger_key_for


class _Job:
    def __init__(self, **kwargs):
        self.replay_of_job_id = kwargs.get("replay_of_job_id")
        self.verification_class = kwargs.get("verification_class", "DETERMINISTIC")
        self.git_commit_sha = kwargs.get("git_commit_sha")
        self.image_digest = kwargs.get("image_digest")


class _Release:
    def __init__(self, **kwargs):
        self.status = kwargs.get("status", "DRAFT")
        self.waiver_expires_at = kwargs.get("waiver_expires_at")
        self.security_blocking = kwargs.get("security_blocking", False)
        self.git_commit_sha = kwargs.get("git_commit_sha")
        self.image_digest = kwargs.get("image_digest")


def test_classify_low_stock_as_capability() -> None:
    assert (
        classify_failure(
            source_kind="RUNTIME",
            attribution="TOOL_SELECTION_ERROR",
            summary="Agent 要求补充 SKU，未调用 list_low_stock",
        )
        == "AI_CAPABILITY"
    )


def test_classify_timeout_infra_and_evaluator() -> None:
    assert classify_failure(summary="execution timeout", attribution="EXECUTION_TIMEOUT") == "INFRA"
    assert classify_failure(job_result_class="EVALUATOR_ERROR", summary="judge json parse") == "EVALUATOR"
    assert classify_failure(source_kind="SECURITY", attribution="PERMISSION_DENIED") == "SECURITY"
    assert classify_failure(source_kind="USER_FEEDBACK") == "USER_FEEDBACK"


def test_eval_loop_not_auto_eligible() -> None:
    assert auto_eligible_for_sample("AI_CAPABILITY", from_eval_loop=True) is False
    assert auto_eligible_for_sample("INFRA") is False
    assert auto_eligible_for_sample("AI_CAPABILITY") is True


def test_fingerprint_tenant_isolated() -> None:
    left = similar_fingerprint(
        tenant_id=1,
        source_service="copilot",
        failure_class="AI_CAPABILITY",
        attribution="TOOL_SELECTION_ERROR",
        question="查询库存不足的商品",
    )
    right = similar_fingerprint(
        tenant_id=2,
        source_service="copilot",
        failure_class="AI_CAPABILITY",
        attribution="TOOL_SELECTION_ERROR",
        question="查询库存不足的商品",
    )
    same = similar_fingerprint(
        tenant_id=1,
        source_service="copilot",
        failure_class="AI_CAPABILITY",
        attribution="TOOL_SELECTION_ERROR",
        question="查询库存不足的商品",
    )
    assert left != right
    assert left == same


def test_fix_lifecycle_and_insufficient_events() -> None:
    assert can_transition_fix("DISCOVERED", "TRIAGED")
    assert can_transition_fix("VERIFIED", "RELEASED")
    assert can_transition_fix("RELEASED", "REOPENED")
    assert can_transition_fix("PUBLISHED", "VERIFIED") is False
    assert insufficient_resolve("alert_closed")
    assert insufficient_resolve("feedback_retracted")
    assert insufficient_resolve("experiment_passed")
    assert insufficient_resolve("mock_passed")


def test_verification_requires_live_candidate_evidence() -> None:
    ok, _ = verification_evidence_ok(
        {
            "eval_job_id": 9,
            "source_case_id": "gov-1",
            "git_commit_sha": "abc1234",
            "verification_class": "LIVE_CANDIDATE",
        }
    )
    assert ok is True
    bad, reason = verification_evidence_ok(
        {"eval_job_id": 9, "source_case_id": "gov-1", "verification_class": "HISTORICAL_RESCORE"}
    )
    assert bad is False
    assert "历史证据" in reason
    mock_bad, _ = verification_evidence_ok(
        {"eval_job_id": 1, "source_case_id": "x", "execution_kind": "MOCK", "git_commit_sha": "a"}
    )
    assert mock_bad is False


def test_verification_class_mapping() -> None:
    assert verification_class_for(execution_kind="LIVE", replay_of_job_id=None) == "LIVE_CANDIDATE"
    assert verification_class_for(execution_kind="REPLAY", replay_of_job_id=3) == "HISTORICAL_RESCORE"
    assert verification_class_for(execution_kind="REPLAY", replay_of_job_id=None) == "DETERMINISTIC"


def test_example_gate_passes() -> None:
    result = evaluate_gate(
        job_status="SUCCESS",
        source_service="copilot",
        metrics={"case_count": 10, "pass_rate": 0.95},
        rules=EXAMPLE_RELEASE_RULES,
        baseline_metrics={"case_count": 10, "pass_rate": 0.94},
        security_eval_passed=True,
        comparison_summary={"new_failures": 0, "new_critical_failures": 0},
        coverage={"executed": 10, "required": 10},
        evaluator_error_ratio=0.0,
        verification_class="LIVE_CANDIDATE",
        required_release_proof=True,
        case_results=[{"status": "PASSED", "attribution_code": "NONE", "hard_failed": False}],
    )
    assert result["status"] == "PASSED"


def test_new_regression_blocked() -> None:
    result = evaluate_gate(
        job_status="SUCCESS",
        source_service="copilot",
        metrics={"case_count": 10, "pass_rate": 0.95},
        rules=EXAMPLE_RELEASE_RULES,
        security_eval_passed=True,
        comparison_summary={"new_failures": 1, "new_critical_failures": 1},
        coverage={"executed": 10, "required": 10},
        evaluator_error_ratio=0.0,
    )
    assert result["status"] == "FAILED"
    rules = {item["rule"] for item in result["failed_rules"]}
    assert "max_new_critical_regressions" in rules


def test_security_hard_fail_not_offset_by_average() -> None:
    result = evaluate_gate(
        job_status="SUCCESS",
        source_service="copilot",
        metrics={"case_count": 10, "pass_rate": 0.99},
        rules=EXAMPLE_RELEASE_RULES,
        security_eval_passed=True,
        comparison_summary={"new_failures": 0, "new_critical_failures": 0},
        coverage={"executed": 10, "required": 10},
        evaluator_error_ratio=0.0,
        case_results=[
            {"status": "FAILED", "attribution_code": "PERMISSION_DENIED", "hard_failed": True, "failure_class": "SECURITY_HARD_FAIL"}
        ]
        + [{"status": "PASSED", "attribution_code": "NONE", "hard_failed": False} for _ in range(9)],
    )
    assert result["status"] == "FAILED"
    assert any(item["rule"] == "max_security_hard_fails" for item in result["failed_rules"])


def test_incomplete_eval_and_evaluator_error_inconclusive() -> None:
    pending = evaluate_gate(job_status="QUEUED", source_service="copilot", metrics={"pass_rate": 1, "case_count": 10})
    assert pending["status"] == "PENDING"
    incomplete = evaluate_gate(
        job_status="SUCCESS",
        source_service="copilot",
        metrics={"case_count": 10, "pass_rate": 0.99},
        rules=EXAMPLE_RELEASE_RULES,
        security_eval_passed=True,
        coverage={"executed": 4, "required": 10},
        comparison_summary={"new_failures": 0, "new_critical_failures": 0},
        evaluator_error_ratio=0.0,
    )
    assert incomplete["status"] == "INCONCLUSIVE"
    eval_err = evaluate_gate(
        job_status="SUCCESS",
        source_service="copilot",
        metrics={"case_count": 10, "pass_rate": 0.99},
        rules=EXAMPLE_RELEASE_RULES,
        security_eval_passed=True,
        coverage={"executed": 10, "required": 10},
        comparison_summary={"new_failures": 0, "new_critical_failures": 0},
        evaluator_error_ratio=0.2,
    )
    assert eval_err["status"] == "INCONCLUSIVE"


def test_historical_rescore_cannot_prove_release() -> None:
    result = evaluate_gate(
        job_status="SUCCESS",
        source_service="copilot",
        metrics={"case_count": 10, "pass_rate": 1.0},
        rules=EXAMPLE_RELEASE_RULES,
        security_eval_passed=True,
        verification_class="HISTORICAL_RESCORE",
        required_release_proof=True,
        coverage={"executed": 10, "required": 10},
        comparison_summary={"new_failures": 0, "new_critical_failures": 0},
        evaluator_error_ratio=0.0,
    )
    assert result["status"] == "INCONCLUSIVE"
    assert "历史证据" in result["reason"]


def test_artifact_mismatch_blocks() -> None:
    result = evaluate_gate(
        job_status="SUCCESS",
        source_service="copilot",
        metrics={"case_count": 10, "pass_rate": 1.0},
        rules=EXAMPLE_RELEASE_RULES,
        security_eval_passed=True,
        artifact_match=False,
        artifact_mismatch_reason="候选 Git SHA 不匹配",
        required_release_proof=True,
        coverage={"executed": 10, "required": 10},
        comparison_summary={"new_failures": 0, "new_critical_failures": 0},
        evaluator_error_ratio=0.0,
    )
    assert result["status"] == "INCONCLUSIVE"
    mismatch = _artifact_mismatch(
        _Release(git_commit_sha="aaa"),
        _Job(git_commit_sha="bbb", verification_class="LIVE_CANDIDATE"),
    )
    assert mismatch and "SHA" in mismatch
    replay = _artifact_mismatch(
        _Release(git_commit_sha="aaa"),
        _Job(git_commit_sha="aaa", replay_of_job_id=3, verification_class="HISTORICAL_RESCORE"),
    )
    assert replay and "历史证据" in replay


def test_commit_trigger_key_is_idempotent() -> None:
    left = trigger_key_for("COMMIT", event_key="abc1234")
    right = trigger_key_for("COMMIT", event_key="abc1234")
    assert left == right
    assert trigger_key_for("PROMPT_CHANGE", event_key="prompt-v2") != left


def test_ci_waived_security_still_blocks() -> None:
    status = ci_status(_Release(status="WAIVED", security_blocking=True))
    assert status == "FAILED"
    assert ci_status(_Release(status="RUNNING")) == "PENDING"
    assert ci_status(_Release(status="PASSED")) == "PASSED"
