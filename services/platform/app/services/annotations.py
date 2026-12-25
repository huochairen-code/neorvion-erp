"""按样本类型校验标注。不要求 RAG 样本填写 Agent 字段。"""

from __future__ import annotations

from typing import Any

COPILOT_FIELDS = (
    "expected_intent",
    "expected_agent",
    "expected_skill",
    "expected_tools",
    "tool_argument_requirements",
    "expected_result",
    "needs_clarification",
    "needs_approval",
    "answer_quality",
    "error_reason",
)
RAG_FIELDS = (
    "expected_answer",
    "expected_documents",
    "expected_evidence",
    "retrieval_relevance",
    "answer_accuracy",
    "has_hallucination",
    "missing_citation",
)


def required_fields(sample_kind: str) -> tuple[str, ...]:
    if sample_kind == "RAG":
        return ("expected_answer",)
    if sample_kind == "COPILOT":
        return ("expected_intent", "error_reason")
    return ("expected_intent",)


def validate_annotation(sample_kind: str, payload: dict[str, Any], *, confirmed: bool) -> dict[str, Any]:
    allowed = set(COPILOT_FIELDS + RAG_FIELDS + ("notes", "dynamic_facts_policy"))
    unknown = set(payload) - allowed
    if unknown:
        raise ValueError(f"未知标注字段: {', '.join(sorted(unknown))}")
    cleaned = {key: payload[key] for key in payload if key in allowed}
    if confirmed:
        for field in required_fields(sample_kind):
            value = cleaned.get(field)
            if value in (None, "", [], {}):
                raise ValueError(f"{sample_kind} 样本确认前必须填写 {field}")
    if sample_kind == "RAG":
        for field in ("expected_agent", "expected_skill", "expected_tools"):
            cleaned.pop(field, None)
    if sample_kind == "COPILOT":
        for field in ("expected_documents", "retrieval_relevance"):
            if not cleaned.get(field):
                cleaned.pop(field, None)
    tools = cleaned.get("expected_tools")
    if isinstance(tools, list):
        cleaned["expected_tools"] = {"required": [str(item) for item in tools if item]}
    return cleaned


def suggest_from_evidence(sample_kind: str, snapshot: dict[str, Any]) -> dict[str, Any]:
    """规则辅助预标注。只能当建议，不能直接进评测集。"""
    intent = snapshot.get("intent") or {}
    route = snapshot.get("agent_route") or {}
    skill = snapshot.get("skill") or {}
    tools = snapshot.get("tool_runs") or []
    citations = snapshot.get("citations") or []
    suggestion: dict[str, Any] = {
        "notes": "规则根据当时执行证据生成，需人工确认",
        "dynamic_facts_policy": "SNAPSHOT_ONLY" if snapshot.get("contains_dynamic_facts") else "STATIC",
    }
    if sample_kind in {"COPILOT", "MIXED"}:
        suggestion["expected_intent"] = (
            intent.get("intent_key") if isinstance(intent, dict) else None
        )
        tasks = route.get("tasks") if isinstance(route, dict) else []
        suggestion["expected_agent"] = tasks[0]["agent_name"] if tasks else None
        suggestion["expected_skill"] = skill.get("skill_key") if isinstance(skill, dict) else None
        suggestion["expected_tools"] = [
            item.get("tool_name") for item in tools if isinstance(item, dict) and item.get("tool_name")
        ]
        suggestion["error_reason"] = snapshot.get("reason") or snapshot.get("error_reason")
        suggestion["needs_clarification"] = bool(
            isinstance(intent, dict) and intent.get("missing_slots")
        )
    if sample_kind in {"RAG", "MIXED"}:
        suggestion["expected_answer"] = snapshot.get("expected_answer") or ""
        suggestion["expected_documents"] = [
            item.get("document_id") for item in citations if isinstance(item, dict)
        ]
        suggestion["expected_evidence"] = citations
        suggestion["has_hallucination"] = snapshot.get("reason") == "HALLUCINATION"
        suggestion["missing_citation"] = not citations
    return {key: value for key, value in suggestion.items() if value not in (None, "", [])}


def to_copilot_case(sample: dict[str, Any], annotation: dict[str, Any], external_key: str) -> dict[str, Any]:
    tools = annotation.get("expected_tools") or {}
    if isinstance(tools, list):
        tools = {"required": tools}
    behavior = {
        "intent": annotation.get("expected_intent"),
        "agent": annotation.get("expected_agent"),
        "skill": annotation.get("expected_skill"),
        "needs_clarification": bool(annotation.get("needs_clarification")),
        "needs_approval": bool(annotation.get("needs_approval")),
        "expected_result": annotation.get("expected_result"),
        "error_reason": annotation.get("error_reason"),
        "answer_quality": annotation.get("answer_quality"),
        "dynamic_facts_policy": annotation.get("dynamic_facts_policy") or "SNAPSHOT_ONLY",
    }
    return {
        "external_key": external_key[:96],
        "case_type": str(sample.get("source_kind") or "governance"),
        "user_input": str(sample.get("user_question") or "")[:4000],
        "expected_behavior": {key: value for key, value in behavior.items() if value not in (None, "")},
        "expected_tools": tools if isinstance(tools, dict) else {"required": []},
        "expected_arguments": annotation.get("tool_argument_requirements") or [],
        "expected_answer_assertions": (
            [{"type": "contains", "value": annotation["expected_answer"]}]
            if annotation.get("expected_answer")
            else []
        ),
        "status": "READY",
        "scenario_config": {
            "source": "platform-governance",
            "sample_id": sample.get("id"),
            "trace_id": sample.get("trace_id"),
            "run_id": sample.get("run_id"),
            "dynamic_facts": bool(sample.get("contains_dynamic_facts")),
        },
    }


def to_knowledge_case(sample: dict[str, Any], annotation: dict[str, Any], external_key: str) -> dict[str, Any]:
    return {
        "question": str(sample.get("user_question") or "")[:8000],
        "expected_answer": str(annotation.get("expected_answer") or "") or None,
        "external_key": external_key[:64],
        "tags": ["platform-governance", str(sample.get("source_kind") or "sample")],
        "needs_human_review": False,
        "is_unanswerable": bool(annotation.get("missing_citation") and not annotation.get("expected_answer")),
    }
