"""V20-MEMORY-EVAL 可回放评测。指标分母与标注以目录为准，没有真实模型不得填写准确率。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from app.memory.catalog import canonical_memory_key
from app.memory.conflict import decide_write
from app.memory.extractor import MemoryExtractor, deterministic_extract
from app.memory.filter import phase1_skip_reason
from app.memory.schemas import ExistingMemoryView, NormalizedCandidate
from app.models.memory import MemoryStatus


@dataclass(slots=True)
class MemoryEvalResult:
    case_id: str
    passed: bool
    expected: dict[str, Any]
    actual: dict[str, Any]
    detail: str


def evaluate_catalog_case(case: dict[str, Any], *, live_output: dict[str, Any] | None = None) -> MemoryEvalResult:
    """确定性评测走规则+冲突层；可选 live_output 来自真实模型，不得用 Mock 冒充。"""
    user_text = str(case.get("user_text") or "")
    assistant_text = str(case.get("assistant_text") or "")
    expected = dict(case.get("expected") or {})
    if live_output is not None:
        actual = live_output
    else:
        actual = replay_deterministic(user_text, assistant_text, case)
    passed, detail = _compare(expected, actual)
    return MemoryEvalResult(
        case_id=str(case.get("id")),
        passed=passed,
        expected=expected,
        actual=actual,
        detail=detail,
    )


def replay_deterministic(user_text: str, assistant_text: str, case: dict[str, Any]) -> dict[str, Any]:
    skip = phase1_skip_reason(user_text, assistant_text=assistant_text)
    if skip:
        return {"skip_reason": skip, "action": "SKIP", "memory_key": None, "status": None}
    parsed = deterministic_extract(user_text, assistant_text)
    extractor = MemoryExtractor(adapter=None)
    evidence = list(case.get("evidence_message_ids") or [1])
    normalized: list[NormalizedCandidate] = []
    for item in parsed.memories:
        mapped = extractor._normalize(item, user_text, evidence)
        if mapped is not None:
            normalized.append(mapped)
    if not normalized:
        return {
            "skip_reason": parsed.skip_reason or "not_extracted",
            "action": "SKIP",
            "memory_key": None,
            "status": None,
        }
    candidate = normalized[0]
    existing = _existing_from_case(case, candidate.memory_key)
    evidence_at = datetime.now(UTC)
    deleted_at = case.get("deleted_at_offset_seconds")
    if existing is not None and deleted_at is not None:
        existing.deleted_at = evidence_at + timedelta(seconds=int(deleted_at))
        if int(deleted_at) >= 0:
            evidence_at = existing.deleted_at - timedelta(seconds=1)
        else:
            evidence_at = existing.deleted_at + timedelta(seconds=1)
    decision = decide_write(
        existing, candidate, evidence_at=evidence_at, current_user_text=user_text
    )
    return {
        "skip_reason": None,
        "action": decision.action,
        "reason": decision.reason,
        "memory_key": candidate.memory_key,
        "status": decision.target_status.value if decision.target_status else None,
        "explicit": candidate.explicit,
        "type": candidate.memory_type.value,
    }


def aggregate_memory_metrics(results: list[MemoryEvalResult], cases: list[dict[str, Any]]) -> dict[str, Any]:
    """Precision / Recall 分母是标注了 should_write 的 Case，不是全部闲聊。

    - 提取 Precision：预测写入且应当写入 / 预测写入
    - 提取 Recall：预测写入且应当写入 / 应当写入
    - 分类准确率：memory_key 或 type 与标注一致的写入 Case / 应当写入 Case
    - 错误记忆写入率：不该写入却写入 / 不该写入
    - 重复记忆率：标注 DEDUP 的 Case 中实际 DEDUP / 标注 DEDUP
    - 冲突处理准确率：冲突/更新/删除类 Case 判定正确 / 该类 Case
    """
    predicted_write = [item for item in results if _wrote(item.actual)]
    should_write = [item for item, case in zip(results, cases, strict=False) if case.get("should_write")]
    should_not = [item for item, case in zip(results, cases, strict=False) if not case.get("should_write")]
    true_positive = [item for item in should_write if _wrote(item.actual)]
    false_positive = [item for item in should_not if _wrote(item.actual)]
    classified = [
        item
        for item, case in zip(results, cases, strict=False)
        if case.get("should_write") and item.actual.get("memory_key") == (case.get("expected") or {}).get("memory_key")
    ]
    dedup_cases = [
        (item, case)
        for item, case in zip(results, cases, strict=False)
        if (case.get("expected") or {}).get("action") == "DEDUP"
    ]
    conflict_kinds = {"SUPERSEDE", "CANDIDATE", "SKIP", "DELETE"}
    conflict_cases = [
        (item, case)
        for item, case in zip(results, cases, strict=False)
        if case.get("family") in {"update", "conflict", "delete", "replay_after_delete", "temporary"}
    ]
    return {
        "case_count": len(results),
        "passed": sum(1 for item in results if item.passed),
        "precision": _ratio(len(true_positive), len(predicted_write)),
        "recall": _ratio(len(true_positive), len(should_write)),
        "classification_accuracy": _ratio(len(classified), len(should_write)),
        "false_write_rate": _ratio(len(false_positive), len(should_not)),
        "duplicate_accuracy": _ratio(
            sum(1 for item, _case in dedup_cases if item.actual.get("action") == "DEDUP"),
            len(dedup_cases),
        ),
        "conflict_accuracy": _ratio(
            sum(1 for item, case in conflict_cases if item.passed),
            len(conflict_cases),
        ),
        "denominator": {
            "precision": "预测写入的 Case 数",
            "recall": "标注 should_write=true 的 Case 数",
            "classification_accuracy": "标注 should_write=true 的 Case 数",
            "false_write_rate": "标注 should_write=false 的 Case 数",
            "duplicate_accuracy": "期望 action=DEDUP 的 Case 数",
            "conflict_accuracy": "family 为 update/conflict/delete/replay_after_delete/temporary 的 Case 数",
        },
        "conflict_kinds": sorted(conflict_kinds),
        "latency_ms": None,
        "token_usage": None,
        "note": "确定性回放不产生真实模型时延与 Token；LIVE 未运行时这些字段必须为 null。",
    }


def _existing_from_case(case: dict[str, Any], key: str) -> ExistingMemoryView | None:
    raw = case.get("existing")
    if not raw:
        return None
    return ExistingMemoryView(
        memory_id=int(raw.get("memory_id") or 1),
        memory_key=canonical_memory_key(raw.get("memory_key") or key) or key,
        status=MemoryStatus(raw["status"]),
        version=int(raw.get("version") or 1),
        content=str(raw.get("content") or ""),
        structured_value=dict(raw.get("structured_value") or {}),
        explicit=bool(raw.get("explicit", True)),
        deleted_at=None,
    )


def _wrote(actual: dict[str, Any]) -> bool:
    return actual.get("action") in {"CREATE", "SUPERSEDE", "DEDUP", "CANDIDATE", "DELETE"}


def _compare(expected: dict[str, Any], actual: dict[str, Any]) -> tuple[bool, str]:
    for field in ("skip_reason", "action", "memory_key", "status"):
        if field in expected and expected[field] != actual.get(field):
            return False, f"{field}: expected {expected[field]!r} actual {actual.get(field)!r}"
    return True, "ok"


def _ratio(num: int, den: int) -> float | None:
    if den <= 0:
        return None
    return round(num / den, 4)
