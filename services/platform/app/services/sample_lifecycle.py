"""样本状态机。非法转换直接拒绝，避免静默覆盖历史评测。"""

from __future__ import annotations

LEGAL_TRANSITIONS: dict[str, frozenset[str]] = {
    "COLLECTED": frozenset({"CLEANING", "INVALID", "ARCHIVED"}),
    "CLEANING": frozenset({"PENDING_LABEL", "CLEAN_FAILED", "INVALID"}),
    "CLEAN_FAILED": frozenset({"CLEANING", "INVALID", "ARCHIVED"}),
    "INVALID": frozenset({"CLEANING", "ARCHIVED"}),
    "PENDING_LABEL": frozenset({"LABELED", "INVALID", "ARCHIVED"}),
    "LABELED": frozenset({"PENDING_REVIEW", "PENDING_LABEL", "REJECTED", "ARCHIVED"}),
    "PENDING_REVIEW": frozenset({"APPROVED", "REJECTED", "PENDING_LABEL", "ARCHIVED"}),
    "REJECTED": frozenset({"PENDING_LABEL", "ARCHIVED"}),
    "APPROVED": frozenset({"PUBLISHED", "PENDING_LABEL", "ARCHIVED"}),
    "PUBLISHED": frozenset({"ARCHIVED"}),
    "ARCHIVED": frozenset(),
}

EDITABLE_STATUSES = frozenset(
    {
        "COLLECTED",
        "CLEANING",
        "CLEAN_FAILED",
        "INVALID",
        "PENDING_LABEL",
        "LABELED",
        "PENDING_REVIEW",
        "REJECTED",
        "APPROVED",
    }
)
REVIEWABLE_STATUSES = frozenset({"LABELED", "PENDING_REVIEW"})
PUBLISHABLE_STATUSES = frozenset({"APPROVED"})


def can_transition(current: str, target: str) -> bool:
    if current == target:
        return True
    return target in LEGAL_TRANSITIONS.get(current, frozenset())


def assert_transition(current: str, target: str) -> str:
    if not can_transition(current, target):
        raise ValueError(f"不允许从 {current} 转到 {target}")
    return target


def can_edit(status: str) -> bool:
    return status in EDITABLE_STATUSES


def can_relabel(status: str) -> bool:
    return status in {
        "PENDING_LABEL",
        "LABELED",
        "PENDING_REVIEW",
        "REJECTED",
        "APPROVED",
    }


def can_review(status: str) -> bool:
    return status in REVIEWABLE_STATUSES or status == "LABELED"


def can_publish(status: str) -> bool:
    return status in PUBLISHABLE_STATUSES
