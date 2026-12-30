"""失败案例修复生命周期。适配 V3 回归候选 + V5 样本状态，不另起一套互斥状态机。"""

from __future__ import annotations

from typing import Any

FIX_STATUSES = (
    "DISCOVERED",
    "TRIAGED",
    "DATASET_READY",
    "FIXING",
    "VERIFIED",
    "RELEASED",
    "REOPENED",
)

LEGAL_FIX_TRANSITIONS: dict[str, frozenset[str]] = {
    "DISCOVERED": frozenset({"TRIAGED", "REOPENED"}),
    "TRIAGED": frozenset({"DATASET_READY", "FIXING", "DISCOVERED"}),
    "DATASET_READY": frozenset({"FIXING", "TRIAGED"}),
    "FIXING": frozenset({"VERIFIED", "DATASET_READY", "REOPENED"}),
    "VERIFIED": frozenset({"RELEASED", "REOPENED", "FIXING"}),
    "RELEASED": frozenset({"REOPENED"}),
    "REOPENED": frozenset({"TRIAGED", "FIXING", "DATASET_READY"}),
}

# 这些事件不能把案例标成已完全解决。
INSUFFICIENT_RESOLVE_EVENTS = frozenset(
    {
        "alert_closed",
        "feedback_retracted",
        "experiment_passed",
        "mock_passed",
        "security_event_closed",
        "finding_closed",
    }
)


def can_transition_fix(current: str, target: str) -> bool:
    if current == target:
        return True
    return target in LEGAL_FIX_TRANSITIONS.get(current, frozenset())


def assert_fix_transition(current: str, target: str) -> str:
    if not can_transition_fix(current, target):
        raise ValueError(f"不允许从修复状态 {current} 转到 {target}")
    return target


def insufficient_resolve(event: str) -> bool:
    return event in INSUFFICIENT_RESOLVE_EVENTS


def verification_evidence_ok(evidence: dict[str, Any] | None) -> tuple[bool, str]:
    """修复验证必须保留 EvalJob、CaseResult 和候选版本证据。"""
    payload = evidence or {}
    if not payload.get("eval_job_id"):
        return False, "缺少对应 EvalJob"
    if not payload.get("case_result_id") and not payload.get("source_case_id"):
        return False, "缺少 CaseResult 证据"
    if payload.get("verification_class") == "HISTORICAL_RESCORE":
        return False, "历史证据重评不能证明新候选版本已修复"
    if payload.get("verification_class") == "DETERMINISTIC" and payload.get("require_live"):
        return False, "关键修复要求 LIVE/E2E 候选评测"
    if payload.get("execution_kind") == "MOCK":
        return False, "仅本地 Mock 通过不能标记为已验证"
    if not (payload.get("git_commit_sha") or payload.get("image_digest") or payload.get("candidate_job_id")):
        return False, "缺少候选版本标识"
    return True, "ok"


def verification_class_for(*, execution_kind: str, replay_of_job_id: int | None) -> str:
    if replay_of_job_id:
        return "HISTORICAL_RESCORE"
    kind = (execution_kind or "REPLAY").upper()
    if kind in {"LIVE", "END_TO_END"}:
        return "LIVE_CANDIDATE"
    if kind == "MOCK":
        return "DETERMINISTIC"
    return "DETERMINISTIC"
