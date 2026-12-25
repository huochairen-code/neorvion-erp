import pytest
from app.schemas.feedback import MessageFeedbackIn
from pydantic import ValidationError


def test_down_requires_reason() -> None:
    with pytest.raises(ValidationError):
        MessageFeedbackIn(rating="DOWN")


def test_up_clears_reason() -> None:
    row = MessageFeedbackIn(rating="UP", reason="INTENT_ERROR", comment="x")
    assert row.reason is None
    assert row.comment == "x"


def test_down_with_reason_ok() -> None:
    row = MessageFeedbackIn(rating="DOWN", reason="TOOL_SELECTION_ERROR", expected_answer="应走低库存查询")
    assert row.reason == "TOOL_SELECTION_ERROR"
    assert "低库存" in row.expected_answer
