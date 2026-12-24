from neorvion_observability.metrics import bound_labels
from neorvion_observability.redaction import is_sensitive_key, redact_value, safe_attributes


def test_drops_authorization_and_api_keys() -> None:
    attrs = safe_attributes(
        {
            "authorization": "Bearer secret",
            "http.request.header.cookie": "sid=1",
            "api_key": "nk_abc",
            "neorvion.run_id": "88",
            "http.status_code": 200,
        }
    )
    assert "authorization" not in attrs
    assert "api_key" not in attrs
    assert attrs["neorvion.run_id"] == "88"
    assert attrs["http.status_code"] == 200


def test_redacts_bearer_tokens_in_values() -> None:
    assert "[REDACTED]" in str(redact_value("Authorization Bearer abcdefghijklmnop"))


def test_prompt_and_sql_keys_are_sensitive() -> None:
    assert is_sensitive_key("db.statement")
    assert is_sensitive_key("prompt")
    assert is_sensitive_key("tool_result")
    assert not is_sensitive_key("neorvion.tool_name")


def test_metrics_drop_high_cardinality_labels() -> None:
    labels = bound_labels(
        {
            "tenant_id": "1",
            "run_id": "99",
            "trace_id": "abc",
            "status": "OK",
            "operation": "copilot.llm",
            "unknown": "x",
        }
    )
    assert labels == {"status": "OK", "operation": "copilot.llm"}
