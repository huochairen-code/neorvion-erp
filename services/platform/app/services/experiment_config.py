"""实验配置冻结、哈希与公平性检查。不含执行器，只描述方案差异。"""

from __future__ import annotations

import hashlib
import json
from typing import Any

SUPPORTED_KINDS = frozenset({"MODEL", "PROMPT", "RAG", "MIXED"})
SUPPORTED_SERVICES = frozenset({"copilot", "knowledge"})
SUPPORTED_PROMPT_PURPOSES = frozenset({"AGENT_ANSWER", "RAG_GENERATION"})
UNSUPPORTED_PROMPT_PURPOSES = frozenset({"INTENT", "JUDGE"})
LIVE_KINDS = frozenset({"LIVE", "END_TO_END"})
MAX_VARIANTS = 6
MAX_REPEATS = 3
MAX_SAMPLES = 200
DEFAULT_SAMPLES = 50
MAX_LIVE_EXPERIMENTS = 1
COMBO_WARNING = "组合变量实验的结果无法直接证明某一项配置独立产生了改善。"
REPLAY_FORBIDDEN = "历史证据重评不能用于证明新模型或新 Prompt 的实际运行效果。"
UNSUPPORTED_RAG = {
    "chunk_size": "需要重建索引，不能仅靠请求参数切换",
    "chunk_overlap": "需要重建索引，不能仅靠请求参数切换",
    "embedding_model": "需要独立索引或知识库版本，当前不支持请求级切换",
    "query_rewrite": "Knowledge 检索入口尚未实现 Query Rewrite",
    "index_version": "当前不支持绑定独立索引版本",
}
RAG_KEYS = (
    "strategy",
    "top_k",
    "candidate_k",
    "vector_k",
    "keyword_k",
    "rrf_k",
    "similarity_threshold",
    "rerank",
    "context_budget_chars",
)
MODEL_KEYS = ("provider", "model", "temperature", "max_tokens")
PROMPT_KEYS = ("prompt_version_id", "prompt_purpose", "prompt_hash", "prompt_content")


def stable_hash(payload: Any) -> str:
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def prompt_hash(content: str, *, purpose: str, variables: list[str] | None = None) -> str:
    return stable_hash(
        {"purpose": purpose, "content": content.strip(), "variables": list(variables or [])}
    )


def _clean(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _clean(item) for key, item in value.items() if item not in (None, "", [], {})}
    if isinstance(value, list):
        return [_clean(item) for item in value]
    return value


def variant_dimensions(config: dict[str, Any]) -> set[str]:
    dims: set[str] = set()
    model = config.get("model") or {}
    if any(model.get(key) not in (None, "") for key in MODEL_KEYS):
        dims.add("MODEL")
    prompt = config.get("prompt") or {}
    if prompt.get("prompt_content") or prompt.get("prompt_version_id") or prompt.get("prompt_hash"):
        dims.add("PROMPT")
    rag = config.get("rag") or {}
    if any(key in rag and rag.get(key) not in (None, "") for key in RAG_KEYS):
        dims.add("RAG")
    return dims


def detect_kind(baseline: dict[str, Any], variants: list[dict[str, Any]]) -> str:
    changed: set[str] = set()
    base_dims = _clean(baseline)
    for item in variants:
        left = _clean(item)
        for dim, keys, bucket in (
            ("MODEL", MODEL_KEYS, "model"),
            ("PROMPT", PROMPT_KEYS, "prompt"),
            ("RAG", RAG_KEYS, "rag"),
        ):
            a = (base_dims.get(bucket) or {}) if isinstance(base_dims.get(bucket), dict) else {}
            b = (left.get(bucket) or {}) if isinstance(left.get(bucket), dict) else {}
            if any(a.get(key) != b.get(key) for key in keys if key in a or key in b):
                changed.add(dim)
    if len(changed) > 1:
        return "MIXED"
    if changed:
        return next(iter(changed))
    return "MIXED"


def combo_required(kind: str) -> bool:
    return kind == "MIXED"


def reject_replay_for_kind(kind: str, execution_kind: str) -> str | None:
    if kind in {"MODEL", "PROMPT", "MIXED"} and execution_kind not in LIVE_KINDS:
        return REPLAY_FORBIDDEN
    return None


def unsupported_rag_keys(rag: dict[str, Any] | None) -> dict[str, str]:
    found: dict[str, str] = {}
    for key, reason in UNSUPPORTED_RAG.items():
        if rag and key in rag and rag.get(key) not in (None, False, ""):
            found[key] = reason
    return found


def validate_prompt_purpose(purpose: str | None, source_service: str) -> str | None:
    if not purpose:
        return None
    if purpose in UNSUPPORTED_PROMPT_PURPOSES:
        return f"{purpose} Prompt 本版本暂不支持真实对比闭环，请使用 AGENT_ANSWER 或 RAG_GENERATION"
    if purpose not in SUPPORTED_PROMPT_PURPOSES:
        return "不支持的 Prompt 用途"
    if purpose == "AGENT_ANSWER" and source_service != "copilot":
        return "Agent 主回答 Prompt 只能用于 Copilot"
    if purpose == "RAG_GENERATION" and source_service != "knowledge":
        return "RAG 生成 Prompt 只能用于 Knowledge"
    return None


def shared_freeze_fields(
    *,
    source_service: str,
    target_id: int,
    dataset_id: int,
    dataset_version: int | None,
    execution_kind: str,
    coverage_scope: str,
    enable_judge: bool,
    case_keys: list[str],
    repeat_count: int,
    max_samples: int | None,
    token_budget: int | None,
    cost_budget: float | None,
    evaluator_versions: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "source_service": source_service,
        "target_id": target_id,
        "dataset_id": dataset_id,
        "dataset_version": dataset_version,
        "execution_kind": execution_kind,
        "coverage_scope": coverage_scope,
        "enable_judge": enable_judge,
        "case_keys": list(case_keys or []),
        "repeat_count": repeat_count,
        "max_samples": max_samples,
        "token_budget": token_budget,
        "cost_budget": cost_budget,
        "evaluator_versions": evaluator_versions or {},
        "traffic_mark": "EVALUATION",
        "forbid_write_tools": True,
        "determinism_note": "大模型实验不能保证完全确定性复现，相同配置仍可能因采样与服务端状态产生差异。",
    }


def variant_snapshot(config: dict[str, Any]) -> dict[str, Any]:
    model = config.get("model") or {}
    return _clean(
        {
            "model": {key: model.get(key) for key in MODEL_KEYS if key in model},
            "prompt": {
                key: (config.get("prompt") or {}).get(key)
                for key in ("prompt_version_id", "prompt_purpose", "prompt_hash", "name", "version")
            },
            "rag": {key: (config.get("rag") or {}).get(key) for key in RAG_KEYS},
        }
    )


def estimate_budget(*, samples: int, repeats: int, variants: int, tokens_per_sample: int = 800) -> dict[str, int]:
    calls = max(samples, 0) * max(repeats, 1) * max(variants, 1)
    return {
        "estimated_model_calls": calls,
        "estimated_tokens": calls * tokens_per_sample,
    }


def over_budget(estimated: dict[str, int], *, token_budget: int | None, max_samples: int | None, samples: int) -> str | None:
    if max_samples is not None and samples > max_samples:
        return f"样本数 {samples} 超过实验上限 {max_samples}"
    if samples > MAX_SAMPLES:
        return f"样本数超过系统上限 {MAX_SAMPLES}"
    if token_budget is not None and estimated["estimated_tokens"] > token_budget:
        return f"预估 Token {estimated['estimated_tokens']} 超过预算 {token_budget}"
    return None


def config_match(expected: dict[str, Any], actual: dict[str, Any], *, keys: list[str]) -> tuple[bool, str | None]:
    missed: list[str] = []
    for key in keys:
        wanted = expected.get(key)
        got = actual.get(key)
        if wanted in (None, "") or got in (None, ""):
            continue
        if str(wanted) != str(got):
            missed.append(f"{key}: 预期 {wanted}，实际 {got}")
    if missed:
        return False, "；".join(missed)
    return True, None


def experiment_catalog() -> dict[str, Any]:
    return {
        "model": {
            "supported_params": list(MODEL_KEYS),
            "note": "必须使用源服务已配置的 OpenAI 兼容端点。不展示、不存储 API Key。不允许改全局环境变量。",
        },
        "prompt": {
            "supported_purposes": sorted(SUPPORTED_PROMPT_PURPOSES),
            "unsupported_purposes": sorted(UNSUPPORTED_PROMPT_PURPOSES),
            "note": "优先闭环 Agent 主回答与 RAG 生成 Prompt。不得绕过 ToolPolicy、Harness、IAM 与审批。",
        },
        "rag": {
            "supported": list(RAG_KEYS),
            "unsupported": {key: reason for key, reason in UNSUPPORTED_RAG.items()},
            "strategies": ["VECTOR", "KEYWORD", "HYBRID"],
        },
        "limits": {
            "max_variants": MAX_VARIANTS,
            "max_repeats": MAX_REPEATS,
            "max_samples": MAX_SAMPLES,
            "default_samples": DEFAULT_SAMPLES,
            "max_live_experiments": MAX_LIVE_EXPERIMENTS,
        },
        "fairness": {
            "combo_warning": COMBO_WARNING,
            "replay_forbidden": REPLAY_FORBIDDEN,
            "determinism_note": "大模型实验不能保证完全确定性复现。",
        },
    }
