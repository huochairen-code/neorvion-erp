from app.core.redaction import redact
from app.services.security import DEFAULT_RULES


def test_redact_secrets_and_tokens() -> None:
    payload = {
        "access_token": "abc",
        "note": "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.aaaa.bbbb",
        "nested": {"api_key": "nk_secret", "ok": 1},
    }
    safe = redact(payload)
    assert safe["access_token"] == "[REDACTED]"
    assert "Bearer" not in str(safe["note"])
    assert safe["nested"]["api_key"] == "[REDACTED]"
    assert safe["nested"]["ok"] == 1


def test_default_rules_distinguish_implemented_and_reserved() -> None:
    codes = {item["code"]: item for item in DEFAULT_RULES}
    assert codes["PERMISSION_DENIED"]["detection_status"] == "IMPLEMENTED"
    assert codes["REPEATED_TOOL_CALL"]["detection_status"] == "IMPLEMENTED"
    assert codes["SYNC_LAG"]["detection_status"] == "IMPLEMENTED"
    assert codes["PROMPT_INJECTION"]["detection_status"] == "RESERVED"
    assert codes["PROMPT_INJECTION"]["enabled"] is False
