from datetime import UTC, datetime

from app.clients.http import SourceClient
from app.services.cursors import decode_cursor, encode_cursor
from app.services.eval_governance import apply_quality_gate, attribute_copilot_case, attribute_knowledge_case
from app.services.security import _fingerprint
from app.core.redaction import redact
from app.models.evaluation import EvalJob


def test_composite_cursor_roundtrip() -> None:
    now = datetime(2026, 12, 20, 1, 2, 3, tzinfo=UTC)
    encoded = encode_cursor(record_id=42, updated_at=now)
    updated, record_id = decode_cursor(encoded)
    assert record_id == 42
    assert updated is not None
    same_time = encode_cursor(record_id=43, updated_at=now)
    _, next_id = decode_cursor(same_time)
    assert next_id == 43


def test_numeric_cursor_still_works() -> None:
    updated, record_id = decode_cursor("18")
    assert updated is None
    assert record_id == 18


def test_quality_gate_inconclusive_when_sample_missing() -> None:
    job = EvalJob(
        target_id=1,
        tenant_id=1,
        source_service="copilot",
        source_dataset_id=1,
        execution_kind="REPLAY",
        triggered_by=1,
        idempotency_key="k1",
        summary_metrics={},
    )
    apply_quality_gate(job)
    assert job.gate_status == "INCONCLUSIVE"


def test_quality_gate_fails_low_pass_rate() -> None:
    job = EvalJob(
        target_id=1,
        tenant_id=1,
        source_service="copilot",
        source_dataset_id=1,
        execution_kind="REPLAY",
        triggered_by=1,
        idempotency_key="k2",
        status="SUCCESS",
        summary_metrics={"case_count": 10, "pass_rate": 0.2},
    )
    apply_quality_gate(job)
    assert job.gate_status == "FAILED"


def test_quality_gate_passes_with_enough_samples() -> None:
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
    apply_quality_gate(job)
    assert job.gate_status == "PASSED"


def test_copilot_attribution_permission() -> None:
    result = attribute_copilot_case({"error_code": "40372", "assertion_results": []})
    assert result["code"] == "PERMISSION_DENIED"
    assert result["source"] == "AUTO"


def test_knowledge_attribution_recall() -> None:
    result = attribute_knowledge_case({"retrieval_metrics": {"recall": 0, "hit_rate": 0}})
    assert result["code"] == "RECALL_FAILURE"


def test_unknown_when_evidence_missing() -> None:
    result = attribute_copilot_case({"task_outcome": "FAILED"})
    assert result["code"] == "UNKNOWN"


def test_fingerprint_stable() -> None:
    assert _fingerprint("SYNC_LAG", 3, "12") == "SYNC_LAG:3:12"


def test_redact_keeps_token_metrics() -> None:
    safe = redact({"input_tokens": 12, "access_token": "abc", "query": "hello@example.com"})
    assert safe["input_tokens"] == 12
    assert safe["access_token"] == "[REDACTED]"
    assert "***" in safe["query"]


def test_source_client_ignores_system_proxy() -> None:
    client = SourceClient("http://127.0.0.1:8010", "iam")
    assert client._client._trust_env is False
