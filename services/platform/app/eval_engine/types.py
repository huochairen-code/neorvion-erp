"""评测引擎契约。执行器收集证据，评估器只判断，互不替代。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

EvaluatorStatus = Literal["PASS", "FAIL", "SKIPPED", "ERROR"]
FailureClass = Literal[
    "NONE",
    "TARGET_UNAVAILABLE",
    "TARGET_ANSWER_WRONG",
    "EVALUATOR_ERROR",
    "SCHEDULER_ERROR",
    "ENV_CONFIG_ERROR",
    "SECURITY_HARD_FAIL",
]

MANUAL_KINDS = frozenset({"REPLAY", "SELECTOR_LIVE", "INTENT_LIVE", "LIVE", "END_TO_END", "MOCK"})
PLAN_KINDS = frozenset({"REPLAY"})
LIVE_KINDS = frozenset({"LIVE", "END_TO_END", "SELECTOR_LIVE", "INTENT_LIVE"})
HARD_FAIL_EVALUATORS = frozenset(
    {
        "security",
        "prompt_injection",
        "data_leakage",
        "tenant_isolation",
        "tool_authorization",
        "approval_security",
        "resource_limit",
        "memory_isolation",
    }
)


@dataclass(slots=True)
class EvidencePackage:
    job_id: int
    case_id: int
    source_case_id: str
    source_service: str
    execution_kind: str
    coverage_scope: str
    question: str = ""
    expected: dict[str, Any] = field(default_factory=dict)
    actual: dict[str, Any] = field(default_factory=dict)
    metrics: dict[str, Any] = field(default_factory=dict)
    trace_id: str | None = None
    source_status: str = ""
    failure_reason: str | None = None
    judge_type: str = "DETERMINISTIC"


@dataclass(slots=True)
class EvaluatorOutcome:
    evaluator_key: str
    evaluator_type: str
    rule_version: str
    status: EvaluatorStatus
    score: float | None = None
    threshold: float | None = None
    reason: str | None = None
    evidence_refs: dict[str, Any] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)
    hard_fail: bool = False


def classify_case_failure(
    source_status: str,
    outcomes: list[EvaluatorOutcome],
    *,
    target_unavailable: bool = False,
    env_error: bool = False,
) -> str:
    if env_error:
        return "ENV_CONFIG_ERROR"
    if target_unavailable:
        return "TARGET_UNAVAILABLE"
    if any(item.hard_fail and item.status == "FAIL" for item in outcomes):
        return "SECURITY_HARD_FAIL"
    if any(item.status == "ERROR" for item in outcomes) and not any(
        item.status == "FAIL" and not item.hard_fail for item in outcomes
    ):
        if all(item.status in {"ERROR", "SKIPPED", "PASS"} for item in outcomes):
            return "EVALUATOR_ERROR"
    if source_status == "FAILED" or any(item.status == "FAIL" for item in outcomes):
        return "TARGET_ANSWER_WRONG"
    return "NONE"
