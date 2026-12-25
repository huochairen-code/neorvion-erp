from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

FeedbackRating = Literal["UP", "DOWN"]
FeedbackReason = Literal[
    "INTENT_ERROR",
    "ANSWER_ERROR",
    "TOOL_SELECTION_ERROR",
    "TOOL_EXECUTION_ERROR",
    "RETRIEVAL_INACCURATE",
    "INCOMPLETE",
    "HALLUCINATION",
    "TOO_SLOW",
    "OTHER",
]


class MessageFeedbackIn(BaseModel):
    rating: FeedbackRating
    reason: FeedbackReason | None = None
    comment: str = Field(default="", max_length=4000)
    expected_answer: str = Field(default="", max_length=8000)

    @field_validator("comment", "expected_answer")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def require_reason_on_down(self) -> MessageFeedbackIn:
        if self.rating == "DOWN" and not self.reason:
            raise ValueError("点踩时必须选择反馈原因")
        if self.rating == "UP":
            self.reason = None
        return self


class MessageFeedbackOut(BaseModel):
    id: int
    conversation_id: int
    message_id: int
    rating: str
    reason: str | None = None
    comment: str = ""
    expected_answer: str = ""
    created_at: datetime
    updated_at: datetime
