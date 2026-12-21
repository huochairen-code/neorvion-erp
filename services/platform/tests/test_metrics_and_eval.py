from app.services.data_sync import _metric_specs, _money
from app.services.evaluation import _judge_type
from app.tasks.locks import lock_key


def test_erp_metrics_keep_currency_code_and_do_not_invent_values() -> None:
    specs = {item["key"]: item for item in _metric_specs(
        "erp",
        {
            "metrics": {
                "sales": {
                    "order_count": 3,
                    "gross_sales_amount": 120.5,
                    "currency_code": "USD",
                },
                "after_sales": {"after_sale_count": 1},
                "inventory": {"total_quantity": 40},
            }
        },
    )}
    assert specs["erp.sales.order_count"]["value"] == 3
    assert specs["erp.sales.gross_amount"]["currency"] == "USD"
    assert specs["erp.sales.gross_amount"]["availability"] == "AVAILABLE"


def test_missing_metric_is_unavailable_not_zero() -> None:
    spec = _money("copilot.estimated_cost", None, None)
    assert spec["value"] is None
    assert spec["availability"] == "UNAVAILABLE"


def test_copilot_metrics_mark_cost_basis() -> None:
    specs = {item["key"]: item for item in _metric_specs(
        "copilot",
        {
            "agent_run_count": 10,
            "agent_success_rate": 0.8,
            "output_tokens": 30,
            "harness_loop_detected": 2,
            "estimated_cost": 1.2,
            "currency": "USD",
            "cost_basis": "copilot_model_calls.estimated_cost",
        },
    )}
    assert specs["copilot.agent_run_count"]["value"] == 10
    assert specs["copilot.output_tokens"]["value"] == 30
    assert specs["copilot.harness_loop_detected"]["value"] == 2
    assert "estimated_cost" in str(specs["copilot.estimated_cost"]["payload"])


def test_judge_type_distinguishes_human_llm_and_deterministic() -> None:
    assert _judge_type({"human_override": True}) == "HUMAN"
    assert _judge_type({"judge_model": "gpt"}) == "LLM_JUDGE"
    assert _judge_type({}) == "DETERMINISTIC"


def test_missing_percentile_is_unavailable() -> None:
    specs = {item["key"]: item for item in _metric_specs("copilot", {"agent_run_count": 1})}
    assert specs["copilot.agent_p99_duration_ms"]["availability"] == "UNAVAILABLE"
    assert specs["copilot.output_tokens"]["value"] is None


def test_lock_key_format() -> None:
    assert lock_key("sync", 12) == "platform:lock:sync:12"
    assert lock_key("eval", "9") == "platform:lock:eval:9"
