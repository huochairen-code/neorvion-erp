"""可复用清洗 Pipeline。不覆盖原始快照，只产出清洗结果与质量问题。"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from app.core.redaction import redact, redact_text

CLEAN_RULE_VERSION = "v5.1"

_ID_CARD_RE = re.compile(
    r"(?<!\d)[1-9]\d{5}(?:18|19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)"
)
_ADDRESS_RE = re.compile(
    r"(?:[\u4e00-\u9fff]{1,8}(?:省|自治区|特别行政区))?"
    r"[\u4e00-\u9fff]{1,8}(?:市|州|盟)[\u4e00-\u9fff]{1,12}(?:区|县|旗|镇|乡)"
    r"[\u4e00-\u9fff0-9]{0,20}(?:路|街|巷|道|号|室)?"
)
_SECRET_LEAK_RE = re.compile(
    r"(?i)(bearer\s+[a-z0-9._\-]+|sk-[a-z0-9]{8,}|nk_[a-z0-9]{8,}|eyj[a-z0-9_\-]{20,}\.[a-z0-9_\-]{10,}|(?:password|passwd|api[_-]?key)\s*=\s*\S+)"
)
_EMAIL_RE = re.compile(r"[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}", re.I)
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?86)?1[3-9]\d{9}(?!\d)")
_DYNAMIC_HINTS = (
    "库存",
    "可用量",
    "现存量",
    "实时库存",
    "当前库存",
    "on_hand",
    "available_qty",
    "qty_on_hand",
)


def normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip()).lower()


def content_hash(
    *,
    question: str,
    answer: str,
    source_kind: str,
    run_id: str | None,
    intent_key: str | None,
    tools: list[str] | None,
) -> str:
    """去重键包含上下文，不只按用户问题。"""
    payload = {
        "q": normalize_text(question),
        "a": normalize_text(answer)[:800],
        "k": source_kind,
        "r": run_id or "",
        "i": intent_key or "",
        "t": sorted(tools or []),
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def source_key(*, source_kind: str, source_service: str, tenant_id: int, source_record_id: str) -> str:
    return f"{source_kind}:{source_service}:{tenant_id}:{source_record_id}"[:220]


def redact_governance_text(value: str, *, max_len: int | None = 4000) -> str:
    text = redact_text(value, max_len=None)
    text = _ID_CARD_RE.sub(lambda m: m.group(0)[:4] + "***", text)
    text = _ADDRESS_RE.sub("[ADDRESS]", text)
    if max_len is not None and len(text) > max_len:
        text = text[:max_len] + "…"
    return text


def _still_sensitive(text: str) -> bool:
    return bool(
        _SECRET_LEAK_RE.search(text)
        or _EMAIL_RE.search(text)
        or _PHONE_RE.search(text)
        or _ID_CARD_RE.search(text)
    )


def detect_dynamic_facts(text: str) -> bool:
    lowered = (text or "").lower()
    return any(hint.lower() in lowered for hint in _DYNAMIC_HINTS)


def clean_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    """返回清洗结果。原始 snapshot 由调用方另行保留。"""
    issues: list[dict[str, str]] = []
    question = str(snapshot.get("user_question") or snapshot.get("question") or "")
    answer = str(snapshot.get("assistant_answer") or snapshot.get("actual_answer") or "")
    cleaned_question = redact_governance_text(question)
    cleaned_answer = redact_governance_text(answer)
    redacted = redact(
        {
            **snapshot,
            "user_question": cleaned_question,
            "assistant_answer": cleaned_answer,
            "comment": redact_governance_text(str(snapshot.get("comment") or ""), max_len=1000),
            "expected_answer": redact_governance_text(
                str(snapshot.get("expected_answer") or ""), max_len=2000
            ),
        },
        max_len=4000,
    )
    if not normalize_text(question):
        issues.append({"code": "MISSING_QUESTION", "message": "用户问题不完整"})
    if not normalize_text(answer) and not snapshot.get("execution_result"):
        issues.append({"code": "MISSING_ANSWER", "message": "缺少 AI 回答或执行结果"})
    if not snapshot.get("trace_id") and not snapshot.get("run_id") and not snapshot.get("source_record_id"):
        issues.append({"code": "MISSING_SOURCE", "message": "缺少来源 Trace 或 Run 引用"})
    combined = f"{cleaned_question}\n{cleaned_answer}"
    redaction_failed = _still_sensitive(combined)
    if redaction_failed:
        issues.append({"code": "REDACTION_FAILED", "message": "清洗后仍检测到疑似敏感信息"})
        cleaned_question = "[REDACTED]"
        cleaned_answer = "[REDACTED]"
        if isinstance(redacted, dict):
            redacted["user_question"] = cleaned_question
            redacted["assistant_answer"] = cleaned_answer
    dynamic = detect_dynamic_facts(question) or detect_dynamic_facts(answer)
    if dynamic:
        issues.append(
            {
                "code": "DYNAMIC_FACTS",
                "message": "样本包含库存/订单等动态业务数据，不得把当时数量当作永久正确答案",
            }
        )
    if issues and any(item["code"] in {"MISSING_QUESTION", "MISSING_ANSWER"} for item in issues):
        issues.append({"code": "LOW_LABEL_VALUE", "message": "缺少必要字段，标注价值不足"})
    reject = next(
        (item["message"] for item in issues if item["code"] in {"REDACTION_FAILED", "MISSING_QUESTION"}),
        None,
    )
    if redaction_failed:
        result = "REJECTED"
    elif any(item["code"] in {"MISSING_QUESTION", "MISSING_ANSWER", "LOW_LABEL_VALUE"} for item in issues):
        result = "INVALID"
    else:
        result = "PASSED"
    return {
        "rule_version": CLEAN_RULE_VERSION,
        "result": result,
        "issues": issues,
        "reject_reason": reject,
        "contains_dynamic_facts": dynamic,
        "redaction_failed": redaction_failed,
        "cleaned_snapshot": redacted if isinstance(redacted, dict) else {"value": redacted},
        "content_hash": content_hash(
            question=cleaned_question,
            answer=cleaned_answer,
            source_kind=str(snapshot.get("source_kind") or ""),
            run_id=str(snapshot.get("run_id") or "") or None,
            intent_key=_intent_key(snapshot),
            tools=_tool_names(snapshot),
        ),
    }


def _intent_key(snapshot: dict[str, Any]) -> str | None:
    intent = snapshot.get("intent")
    if isinstance(intent, dict):
        return str(intent.get("intent_key") or intent.get("decision") or "") or None
    return None


def _tool_names(snapshot: dict[str, Any]) -> list[str]:
    tools = snapshot.get("tool_runs") or snapshot.get("expected_tools") or []
    names: list[str] = []
    if isinstance(tools, list):
        for item in tools:
            if isinstance(item, str):
                names.append(item)
            elif isinstance(item, dict) and item.get("tool_name"):
                names.append(str(item["tool_name"]))
    return names


def annotation_is_suggestion(origin: str, confirmed: bool) -> bool:
    return origin in {"LLM_ASSIST", "RULE_ASSIST"} and not confirmed
