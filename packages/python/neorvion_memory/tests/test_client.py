from neorvion_memory.client import empty_query_result
from neorvion_memory.dto import MemoryQueryRequest
from neorvion_memory.errors import MemoryAuthError


def test_empty_query_result_is_degraded() -> None:
    result = empty_query_result(reason="timeout")
    assert result.degraded is True
    assert result.items == []
    assert result.degrade_reason == "timeout"


def test_query_request_forbids_identity_spoof_fields() -> None:
    payload = MemoryQueryRequest(limit=3, memory_keys=["copilot.response.language"])
    dumped = payload.model_dump()
    assert "tenant_id" not in dumped
    assert "user_id" not in dumped
    assert "service_id" not in dumped


def test_auth_error_is_not_retryable_type() -> None:
    error = MemoryAuthError("denied", code=40380, status_code=403)
    assert error.status_code == 403
    assert error.code == 40380
