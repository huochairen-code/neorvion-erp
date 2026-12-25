import pytest
from app.schemas.feedback import MessageFeedbackIn
from pydantic import ValidationError


def test_knowledge_down_requires_reason() -> None:
    with pytest.raises(ValidationError):
        MessageFeedbackIn(rating="DOWN")


def test_knowledge_up_ok() -> None:
    row = MessageFeedbackIn(rating="UP")
    assert row.reason is None
