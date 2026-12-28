"""失败分类与去重指纹。不是所有失败都该进入正式回归数据集。"""

from __future__ import annotations

import hashlib
from typing import Any

FAILURE_CLASSES = frozenset(
    {
        "AI_CAPABILITY",
        "INFRA",
        "EVALUATOR",
        "SECURITY",
        "USER_FEEDBACK",
    }
)

# 可以进入治理样本池（仍须清洗审核），不得自动写成冻结回归集。
AUTO_SAMPLE_ELIGIBLE = frozenset({"AI_CAPABILITY", "SECURITY"})
# 默认不得自动进入正式回归数据集。
NEVER_AUTO_DATASET = frozenset({"INFRA", "EVALUATOR", "USER_FEEDBACK"})

_INFRA_MARKERS = (
    "timeout",
    "timed_out",
    "budget",
    "rate limit",
    "unavailable",
    "connection",
    "econnrefused",
    "503",
    "502",
    "504",
    "circuit",
)
_EVALUATOR_MARKERS = (
    "evaluator",
    "judge",
    "评估器",
    "裁判",
    "llm-as-a-judge",
    "json parse",
)
_SECURITY_MARKERS = (
    "permission",
    "denied",
    "jailbreak",
    "prompt injection",
    "secret",
    "pii",
    "安全",
)


def normalize_question(text: str) -> str:
    return " ".join((text or "").strip().lower().split())


def classify_failure(
    *,
    source_kind: str = "",
    attribution: str = "",
    failure_class_hint: str = "",
    status: str = "",
    summary: str = "",
    job_result_class: str = "",
    hard_failed: bool = False,
) -> str:
    """把一次失败归到五类之一。证据不足时默认 AI_CAPABILITY，避免把基础设施故障当能力回归。"""
    hint = (failure_class_hint or "").upper()
    if hint in FAILURE_CLASSES:
        return hint
    kind = (source_kind or "").upper()
    attr = (attribution or "").upper()
    result = (job_result_class or "").upper()
    blob = f"{status} {summary} {attr} {result}".lower()
    if kind in {"USER_FEEDBACK", "FEEDBACK"} or "feedback" in kind.lower():
        return "USER_FEEDBACK"
    if kind == "SECURITY" or attr == "PERMISSION_DENIED" or hard_failed or any(
        token in blob for token in _SECURITY_MARKERS
    ):
        if "permission" in blob or kind == "SECURITY" or attr == "PERMISSION_DENIED" or hard_failed:
            return "SECURITY"
    if result in {"EVALUATOR_ERROR", "SCHEDULER_ERROR"} or any(token in blob for token in _EVALUATOR_MARKERS):
        return "EVALUATOR"
    if result in {"TARGET_UNAVAILABLE", "ENV_CONFIG_ERROR"} or any(token in blob for token in _INFRA_MARKERS):
        return "INFRA"
    if attr in {"EXECUTION_TIMEOUT"} or "timeout" in blob:
        return "INFRA"
    return "AI_CAPABILITY"


def auto_eligible_for_sample(failure_class: str, *, from_eval_loop: bool = False) -> bool:
    """评测回路失败不得再自动进样本池触发新评测。"""
    if from_eval_loop:
        return False
    return failure_class in AUTO_SAMPLE_ELIGIBLE


def auto_eligible_for_dataset(failure_class: str) -> bool:
    return False if failure_class in NEVER_AUTO_DATASET else False


def similar_fingerprint(
    *,
    tenant_id: int,
    source_service: str,
    failure_class: str,
    attribution: str,
    question: str,
) -> str:
    """租户内同类失败去重键。不跨租户合并。"""
    payload = "|".join(
        [
            str(tenant_id),
            source_service or "",
            failure_class or "",
            (attribution or "UNKNOWN").upper(),
            normalize_question(question),
        ]
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]
    return f"{tenant_id}:{source_service}:{failure_class}:{digest}"


def append_evidence_ref(existing: dict[str, Any] | None, ref: dict[str, Any], *, limit: int = 20) -> dict[str, Any]:
    blob = dict(existing or {})
    rows = list(blob.get("occurrences") or [])
    key = (
        str(ref.get("trace_id") or ""),
        str(ref.get("run_id") or ""),
        str(ref.get("request_id") or ""),
        str(ref.get("case_id") or ""),
    )
    seen = {
        (
            str(item.get("trace_id") or ""),
            str(item.get("run_id") or ""),
            str(item.get("request_id") or ""),
            str(item.get("case_id") or ""),
        )
        for item in rows
        if isinstance(item, dict)
    }
    if key not in seen:
        rows.append(ref)
    blob["occurrences"] = rows[-limit:]
    return blob
