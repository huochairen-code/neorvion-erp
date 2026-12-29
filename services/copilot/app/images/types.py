from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class ProviderTaskStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELED = "CANCELED"
    UNKNOWN = "UNKNOWN"


class SubmissionOutcome(StrEnum):
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class GenerationSubmit:
    model: str
    prompt: str
    negative_prompt: str = ""
    size: str = "1280*1280"
    n: int = 1
    prompt_extend: bool = True
    watermark: bool = False
    seed: int | None = None


@dataclass(frozen=True)
class EditSubmit:
    model: str
    prompt: str
    images: tuple[str, ...]
    negative_prompt: str = ""
    size: str = "1K"
    n: int = 1
    prompt_extend: bool = True
    watermark: bool = False
    seed: int | None = None
    enable_interleave: bool = False


@dataclass(frozen=True)
class ImageCandidate:
    index: int
    url: str | None
    actual_prompt: str | None = None
    error_code: str | None = None
    error_message: str | None = None


@dataclass(frozen=True)
class SubmitResult:
    outcome: SubmissionOutcome
    provider_task_id: str | None = None
    provider_status: ProviderTaskStatus | None = None
    request_id: str | None = None
    error_code: str | None = None
    error_message: str | None = None


@dataclass(frozen=True)
class ProviderTaskView:
    provider_task_id: str
    status: ProviderTaskStatus
    request_id: str | None = None
    images: tuple[ImageCandidate, ...] = ()
    error_code: str | None = None
    error_message: str | None = None
    usage: dict[str, Any] = field(default_factory=dict)
    finished: bool = False


class ImageProviderError(Exception):
    def __init__(
        self,
        message: str,
        *,
        code: str = "ProviderError",
        retryable: bool = False,
        unknown_submission: bool = False,
        request_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.retryable = retryable
        self.unknown_submission = unknown_submission
        self.request_id = request_id
