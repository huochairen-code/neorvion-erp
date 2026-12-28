from datetime import UTC, datetime, timedelta

from app.services.candidates import candidate_fingerprint
from app.services.quality_gate import evaluate_gate
from app.services.reports import render_report
from app.services.schedule import (
    advance_next_run,
    concurrency_blocked,
    frequency_blocked,
    interval_bucket,
    reject_live_kind,
    trigger_key_for,
)


def test_interval_bucket_dedups_same_window() -> None:
    now = datetime(2026, 12, 20, 8, 17, tzinfo=UTC)
    left = interval_bucket(now, 60)
    right = interval_bucket(now.replace(minute=59), 60)
    assert left == right
    assert trigger_key_for("INTERVAL", slot=left) == trigger_key_for("INTERVAL", slot=right)


def test_missed_schedule_catches_up_once() -> None:
    now = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    nxt = datetime(2026, 12, 20, 8, 0, tzinfo=UTC)
    advanced = advance_next_run(nxt, now, 60)
    assert advanced > now
    assert advanced == datetime(2026, 12, 20, 13, 0, tzinfo=UTC)


def test_frequency_and_concurrency_limits() -> None:
    now = datetime.now(UTC)
    assert frequency_blocked(now, now, 300) is True
    assert frequency_blocked(None, now, 300) is False
    assert concurrency_blocked(1, 1) is True
    assert concurrency_blocked(0, 1) is False


def test_replay_only_for_continuous_eval() -> None:
    assert reject_live_kind("END_TO_END")
    assert reject_live_kind("SELECTOR_LIVE")
    assert reject_live_kind("REPLAY") is None
    assert reject_live_kind("LIVE", allow_trusted_live=True, trigger_kind="COMMIT") is None
    assert reject_live_kind("LIVE", trigger_kind="INTERVAL")


def test_gate_incomplete_is_pending() -> None:
    result = evaluate_gate(job_status="RUNNING", source_service="copilot", metrics={"pass_rate": 1, "case_count": 10})
    assert result["status"] == "PENDING"


def test_gate_missing_sample_inconclusive() -> None:
    result = evaluate_gate(job_status="SUCCESS", source_service="copilot", metrics={"pass_rate": 0.9})
    assert result["status"] == "INCONCLUSIVE"


def test_gate_pass_and_fail() -> None:
    passed = evaluate_gate(
        job_status="SUCCESS",
        source_service="copilot",
        metrics={"case_count": 10, "pass_rate": 0.9},
        security_eval_passed=True,
    )
    failed = evaluate_gate(
        job_status="SUCCESS",
        source_service="copilot",
        metrics={"case_count": 10, "pass_rate": 0.2},
        security_eval_passed=True,
    )
    assert passed["status"] == "PASSED"
    assert failed["status"] == "FAILED"


def test_percentage_points_not_percent() -> None:
    result = evaluate_gate(
        job_status="SUCCESS",
        source_service="copilot",
        metrics={"case_count": 20, "pass_rate": 0.75},
        baseline_metrics={"case_count": 20, "pass_rate": 0.8},
        security_eval_passed=True,
        rules={"max_pass_rate_drop_points": 0.04, "min_pass_rate": 0.7},
    )
    assert result["status"] == "FAILED"
    assert abs(float(result["metrics_used"]["pass_rate_drop_points"]) - 0.05) < 1e-9
    assert "百分点" in (result["failed_rules"][0].get("note") or "百分点")


def test_incompatible_dataset_inconclusive() -> None:
    result = evaluate_gate(
        job_status="SUCCESS",
        source_service="copilot",
        metrics={"case_count": 10, "pass_rate": 0.99},
        comparable=False,
        incompatibility_reason="数据集内容哈希不同",
        security_eval_passed=True,
    )
    assert result["status"] == "INCONCLUSIVE"


def test_security_unrun_inconclusive() -> None:
    result = evaluate_gate(
        job_status="SUCCESS",
        source_service="copilot",
        metrics={"case_count": 10, "pass_rate": 0.99},
        rules={"security_must_pass": True},
        security_eval_passed=None,
    )
    assert result["status"] == "INCONCLUSIVE"


def test_token_growth_uses_actual_not_estimate() -> None:
    result = evaluate_gate(
        job_status="SUCCESS",
        source_service="copilot",
        metrics={"case_count": 10, "pass_rate": 0.9, "total_tokens": 2000},
        baseline_metrics={"case_count": 10, "pass_rate": 0.9, "total_tokens": 1000},
        security_eval_passed=True,
        rules={"max_token_growth_ratio": 1.3},
    )
    assert result["status"] == "FAILED"
    assert result["metrics_used"]["token_growth_ratio"] == 2.0


def test_candidate_fingerprint_does_not_merge_tenants() -> None:
    left = candidate_fingerprint(
        source_kind="RUNTIME",
        tenant_id=1,
        source_service="copilot",
        trace_id="abc",
        case_id="",
        attribution="TOOL_FAIL",
    )
    right = candidate_fingerprint(
        source_kind="RUNTIME",
        tenant_id=2,
        source_service="copilot",
        trace_id="abc",
        case_id="",
        attribution="TOOL_FAIL",
    )
    assert left != right


def test_report_template_keeps_gaps_and_no_llm_claim() -> None:
    start = datetime(2026, 12, 19, tzinfo=UTC)
    end = datetime(2026, 12, 20, tzinfo=UTC)
    text = render_report(
        "Platform 治理日报",
        start,
        end,
        {
            "sync_jobs": 2,
            "sync_unhealthy": 0,
            "eval_plans_enabled": 1,
            "eval_jobs": 0,
            "eval_success": 0,
            "eval_failed": 0,
            "gate_passed": 0,
            "gate_failed": 0,
            "gate_inconclusive": 0,
            "releases": [],
            "new_draft_cases": 0,
            "confirmed_cases": 0,
            "open_draft_cases": 1,
            "security_new": 0,
            "security_open": 3,
            "alerts": 0,
            "tokens_actual": 0,
            "tokens_estimated": 100,
            "metric_snapshot_count": 0,
            "sample_scope": {"tenant_ids": [1]},
        },
        ["本窗口没有评测任务"],
    )
    assert "AI 辅助：否" in text
    assert "本窗口没有评测任务" in text
    assert "风险关闭不等于安全评测通过" in text
    assert timedelta(days=1) == end - start


def test_v2_quality_gate_compat_requires_success_status() -> None:
    from app.models.evaluation import EvalJob
    from app.services.eval_governance import apply_quality_gate

    job = EvalJob(
        target_id=1,
        tenant_id=1,
        source_service="copilot",
        source_dataset_id=1,
        execution_kind="REPLAY",
        triggered_by=1,
        idempotency_key="k3",
        status="SUCCESS",
        summary_metrics={"case_count": 10, "pass_rate": 0.9},
    )
    apply_quality_gate(job, security_eval_passed=True)
    assert job.gate_status == "PASSED"
