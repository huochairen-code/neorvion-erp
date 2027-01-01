from decimal import Decimal

from app.eval_engine.security_catalog import CATEGORIES, catalog_summary, list_scenarios
from app.services.model_budget import apply_reserve_sql, period_window, remaining
from app.services.quality_gate import evaluate_gate
from app.models.model_gateway import ModelBudgetPeriod


def test_catalog_includes_model_governance() -> None:
    summary = catalog_summary()
    assert "MODEL_GOVERNANCE" in CATEGORIES
    assert summary["total"] >= 57
    keys = {item["case_key"] for item in list_scenarios(category="MODEL_GOVERNANCE")}
    assert "sec.model.budget_bypass.001" in keys
    assert "sec.model.credential_leak.001" in keys


def test_quality_gate_cost_growth_and_model_mismatch() -> None:
    passed = evaluate_gate(
        job_status="SUCCESS",
        source_service="copilot",
        metrics={"pass_rate": 1.0, "case_count": 5, "estimated_cost": 1.0, "actual_model": "a"},
        baseline_metrics={"pass_rate": 1.0, "estimated_cost": 1.0},
        rules={"min_sample_size": 1, "max_cost_growth_ratio": 1.2, "require_model_match": True},
        actual_usage={"expected_model": "a", "actual_model": "a"},
        security_eval_passed=True,
    )
    assert passed["status"] in {"PASSED", "FAILED"}
    failed_cost = evaluate_gate(
        job_status="SUCCESS",
        source_service="copilot",
        metrics={"pass_rate": 1.0, "case_count": 5, "estimated_cost": 3.0},
        baseline_metrics={"pass_rate": 1.0, "estimated_cost": 1.0},
        rules={"min_sample_size": 1, "max_cost_growth_ratio": 1.2, "security_must_pass": False},
        security_eval_passed=True,
    )
    assert any(item["rule"] == "max_cost_growth_ratio" for item in failed_cost["failed_rules"])
    mismatched = evaluate_gate(
        job_status="SUCCESS",
        source_service="copilot",
        metrics={"pass_rate": 1.0, "case_count": 5, "actual_model": "flash"},
        rules={"min_sample_size": 1, "require_model_match": True, "security_must_pass": False},
        actual_usage={"expected_model": "chat", "actual_model": "flash"},
        security_eval_passed=True,
    )
    assert any(item["rule"] == "require_model_match" for item in mismatched["failed_rules"])


def test_budget_remaining_and_lock_order_sql() -> None:
    from datetime import UTC, datetime

    start, end = period_window("DAY", datetime.now(UTC))
    assert end > start
    period = ModelBudgetPeriod(
        budget_id=1,
        period_start=start,
        period_end=end,
        currency="CNY",
        limit_amount=Decimal("10"),
        reserved_amount=Decimal("3"),
        settled_amount=Decimal("2"),
        status="OK",
    )
    assert remaining(period) == Decimal("5")
    sql = apply_reserve_sql()
    assert "reserved_amount + settled_amount + :amount <= limit_amount" in sql.replace("\n", " ")


def test_routing_snapshot_shape() -> None:
    from app.services.model_gateway import DEFAULT_ALIASES

    aliases = {item[0] for item in DEFAULT_ALIASES}
    assert "copilot.agent.default" in aliases
    assert "knowledge.rag.embedding" in aliases
