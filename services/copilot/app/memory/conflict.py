"""确定性冲突处理。优先规范化 Key，不引入 Embedding 聚类。"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from app.memory.catalog import get_spec
from app.memory.filter import contains_injection, contains_sensitive
from app.memory.schemas import ExistingMemoryView, NormalizedCandidate, WriteDecision
from app.models.memory import MemoryStatus


def canonical_value(value: dict[str, Any] | None) -> str:
    return json.dumps(value or {}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def values_equal(left: dict[str, Any] | None, right: dict[str, Any] | None) -> bool:
    return canonical_value(left) == canonical_value(right)


def decide_write(
    existing: ExistingMemoryView | None,
    candidate: NormalizedCandidate,
    *,
    evidence_at: datetime | None = None,
    current_user_text: str = "",
) -> WriteDecision:
    """根据已有记忆与规范化候选决定写入动作。

    confidence 只是辅助信号，不能单独决定写入 ACTIVE。
    用户删除后的旧任务重放不得复活记忆。
    """
    if contains_sensitive(candidate.content) or contains_injection(candidate.content):
        return WriteDecision(action="SKIP", reason="unsafe_content")
    if candidate.operation == "NONE" and not candidate.explicit:
        return WriteDecision(action="SKIP", reason="not_worth_saving")
    if existing is not None and existing.status == MemoryStatus.DELETED:
        if evidence_at is not None and existing.deleted_at is not None and evidence_at <= existing.deleted_at:
            return WriteDecision(
                action="SKIP",
                reason="deleted_tombstone",
                existing_id=existing.memory_id,
                existing_version=existing.version,
            )
        if not candidate.explicit:
            return WriteDecision(action="SKIP", reason="deleted_requires_explicit")
        return WriteDecision(
            action="CREATE",
            reason="recreate_after_delete",
            target_status=_active_or_candidate(candidate),
        )
    if candidate.inferred and not candidate.explicit and candidate.operation != "DELETE":
        if existing is None:
            return WriteDecision(
                action="CANDIDATE",
                reason="inferred_unconfirmed",
                target_status=MemoryStatus.CANDIDATE,
            )
        if existing.status == MemoryStatus.ACTIVE:
            if values_equal(existing.structured_value, candidate.value):
                return WriteDecision(
                    action="DEDUP",
                    reason="inferred_same_active",
                    target_status=MemoryStatus.ACTIVE,
                    existing_id=existing.memory_id,
                    existing_version=existing.version,
                )
            return WriteDecision(
                action="CANDIDATE",
                reason="inferred_conflict",
                target_status=MemoryStatus.CANDIDATE,
                existing_id=existing.memory_id,
                existing_version=existing.version,
            )

    if candidate.operation == "DELETE":
        if existing is None or existing.status in {MemoryStatus.DELETED, MemoryStatus.SUPERSEDED}:
            return WriteDecision(action="SKIP", reason="delete_missing")
        if not candidate.explicit:
            return WriteDecision(action="SKIP", reason="delete_not_explicit")
        return WriteDecision(
            action="DELETE",
            reason="explicit_delete",
            target_status=MemoryStatus.DELETED,
            existing_id=existing.memory_id,
            existing_version=existing.version,
        )

    if existing is None:
        return WriteDecision(
            action="CREATE",
            reason="new_memory",
            target_status=_active_or_candidate(candidate),
        )

    if existing.status == MemoryStatus.CANDIDATE:
        if values_equal(existing.structured_value, candidate.value):
            if candidate.explicit and _may_auto_save(candidate):
                return WriteDecision(
                    action="SUPERSEDE",
                    reason="confirm_same_candidate",
                    target_status=MemoryStatus.ACTIVE,
                    existing_id=existing.memory_id,
                    existing_version=existing.version,
                )
            return WriteDecision(
                action="DEDUP",
                reason="same_candidate",
                target_status=MemoryStatus.CANDIDATE,
                existing_id=existing.memory_id,
                existing_version=existing.version,
            )
        if candidate.explicit:
            return WriteDecision(
                action="SUPERSEDE",
                reason="replace_candidate",
                target_status=_active_or_candidate(candidate),
                existing_id=existing.memory_id,
                existing_version=existing.version,
            )
        return WriteDecision(
            action="CANDIDATE",
            reason="keep_existing_candidate",
            target_status=MemoryStatus.CANDIDATE,
            existing_id=existing.memory_id,
            existing_version=existing.version,
        )

    if existing.status == MemoryStatus.ACTIVE:
        if values_equal(existing.structured_value, candidate.value) or _similar_content(
            existing.content, candidate.content
        ):
            return WriteDecision(
                action="DEDUP",
                reason="repeat_active",
                target_status=MemoryStatus.ACTIVE,
                existing_id=existing.memory_id,
                existing_version=existing.version,
            )
        if candidate.explicit and candidate.operation in {"UPSERT", "UPDATE"}:
            return WriteDecision(
                action="SUPERSEDE",
                reason="explicit_update",
                target_status=MemoryStatus.ACTIVE,
                existing_id=existing.memory_id,
                existing_version=existing.version,
            )
        if looks_temporary_override(current_user_text):
            return WriteDecision(
                action="SKIP",
                reason="temporary_override",
                existing_id=existing.memory_id,
                existing_version=existing.version,
            )
        return WriteDecision(
            action="CANDIDATE",
            reason="unclear_conflict",
            target_status=MemoryStatus.CANDIDATE,
            existing_id=existing.memory_id,
            existing_version=existing.version,
        )

    return WriteDecision(action="SKIP", reason="unhandled_status")


def _may_auto_save(candidate: NormalizedCandidate) -> bool:
    spec = get_spec(candidate.memory_key)
    if spec is not None and not spec.auto_save:
        return False
    return candidate.explicit and candidate.auto_save


def _active_or_candidate(candidate: NormalizedCandidate) -> MemoryStatus:
    if _may_auto_save(candidate):
        return MemoryStatus.ACTIVE
    return MemoryStatus.CANDIDATE


def _similar_content(left: str, right: str) -> bool:
    return left.strip() == right.strip()


def looks_temporary_override(text: str) -> bool:
    from app.memory.filter import looks_temporary

    return looks_temporary(text)
