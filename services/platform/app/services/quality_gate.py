"""质量门禁评估。

百分数变化：相对基线的比例，例如 80% → 76% 是相对下降 5%。
百分点变化：通过率相减，例如 80% → 75% 是下降 5 个百分点。
两者不得混用。评测未完成、样本不足、指标缺失时必须 INCONCLUSIVE。
"""

from __future__ import annotations

from typing import Any

from app.models.evaluation import EvalCaseResult, EvalJob

DEFAULT_AGENT_RULES: dict[str, Any] = {
    "min_pass_rate": 0.8,
    "min_sample_size": 5,
    "min_critical_pass_rate": 1.0,
    "max_latency_regression_ratio": 1.2,
    "max_token_growth_ratio": 1.3,
    "max_pass_rate_drop_points": 0.05,
    "security_must_pass": False,
}

DEFAULT_RAG_RULES: dict[str, Any] = {
    "min_pass_rate": 0.8,
    "min_sample_size": 5,
    "min_recall_at_k": 0.5,
    "min_mrr": 0.4,
    "min_ndcg": 0.4,
    "max_latency_regression_ratio": 1.2,
    "max_token_growth_ratio": 1.3,
    "max_pass_rate_drop_points": 0.05,
    "security_must_pass": False,
}

_CRITICAL_ATTRS = {
    "PERMISSION_DENIED",
    "TOOL_SELECTION_ERROR",
    "TOOL_EXECUTION_FAILURE",
}


def default_rules_for(source_service: str) -> dict[str, Any]:
    if source_service == "knowledge":
        return dict(DEFAULT_RAG_RULES)
    return dict(DEFAULT_AGENT_RULES)


def _num(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _metric(metrics: dict[str, Any], *keys: str) -> Any:
    current: Any = metrics
    for key in keys:
        if not isinstance(current, dict):
            return None
        if key in current:
            current = current[key]
            continue
        generation = current.get("generation") if isinstance(current.get("generation"), dict) else None
        retrieval = current.get("retrieval") if isinstance(current.get("retrieval"), dict) else None
        if generation and key in generation:
            current = generation[key]
            continue
        if retrieval and key in retrieval:
            current = retrieval[key]
            continue
        return None
    return current


def extract_pass_rate(metrics: dict[str, Any]) -> float | None:
    return _num(
        metrics.get("pass_rate")
        or metrics.get("success_rate")
        or (metrics.get("generation") or {}).get("pass_rate")
    )


def extract_sample_size(metrics: dict[str, Any], case_count: int | None = None) -> int | None:
    raw = metrics.get("case_count") or metrics.get("total") or metrics.get("n") or case_count
    value = _num(raw)
    return int(value) if value is not None else None


def extract_latency_ms(metrics: dict[str, Any]) -> float | None:
    return _num(
        metrics.get("latency_p95_ms")
        or metrics.get("p95_ms")
        or metrics.get("avg_duration_ms")
        or metrics.get("duration_ms")
    )


def extract_tokens(metrics: dict[str, Any], usage: dict[str, Any] | None = None) -> float | None:
    blob = {**(usage or {}), **metrics}
    return _num(
        blob.get("total_tokens")
        or blob.get("token_usage")
        or blob.get("input_tokens")
        or (blob.get("usage") or {}).get("total_tokens")
    )


def extract_rag_metric(metrics: dict[str, Any], name: str) -> float | None:
    retrieval = metrics.get("retrieval") if isinstance(metrics.get("retrieval"), dict) else {}
    aliases = {
        "recall": ("recall@5", "recall@3", "recall", "recall_at_k"),
        "mrr": ("mrr", "MRR"),
        "ndcg": ("ndcg@5", "ndcg@3", "ndcg", "ndcg_at_k"),
    }
    for key in aliases.get(name, (name,)):
        value = _num(retrieval.get(key) or metrics.get(key))
        if value is not None:
            return value
    return None


def evaluate_gate(
    *,
    job_status: str,
    source_service: str,
    metrics: dict[str, Any],
    rules: dict[str, Any] | None = None,
    baseline_metrics: dict[str, Any] | None = None,
    case_results: list[dict[str, Any]] | None = None,
    security_eval_passed: bool | None = None,
    comparable: bool = True,
    incompatibility_reason: str | None = None,
    actual_usage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """纯函数门禁。返回 status / failed_rules / metrics_used，不写库。"""
    policy = {**default_rules_for(source_service), **(rules or {})}
    used: dict[str, Any] = {}
    failed: list[dict[str, Any]] = []
    reasons: list[str] = []

    def inconclusive(reason: str) -> dict[str, Any]:
        return {
            "status": "INCONCLUSIVE",
            "reason": reason,
            "gates": policy,
            "metrics_used": used,
            "failed_rules": failed,
            "change_notes": {
                "percent_vs_percentage_points": (
                    "相对百分数=(候选-基线)/基线；百分点=候选-基线。"
                    "例如通过率 80%→75% 是下降 5 个百分点，相对下降 6.25%。"
                )
            },
        }

    if job_status not in {"SUCCESS"}:
        return inconclusive("评测未完成，不能判定通过")
    if not comparable:
        return inconclusive(incompatibility_reason or "数据集或指标口径不兼容")

    sample = extract_sample_size(metrics, len(case_results) if case_results is not None else None)
    used["sample_size"] = sample
    if sample is None:
        return inconclusive("缺少样本数量，不能判定通过")
    min_sample = int(policy.get("min_sample_size") or 0)
    if sample < min_sample:
        return inconclusive(f"样本量 {sample} 低于门禁 {min_sample}")

    pass_rate = extract_pass_rate(metrics)
    used["pass_rate"] = pass_rate
    if pass_rate is None:
        return inconclusive("缺少通过率")

    min_pass = float(policy.get("min_pass_rate") or 0)
    if pass_rate < min_pass:
        failed.append({"rule": "min_pass_rate", "actual": pass_rate, "threshold": min_pass})
        reasons.append("通过率低于固定阈值")

    cases = case_results or []
    if cases:
        critical = [row for row in cases if row.get("attribution_code") in _CRITICAL_ATTRS]
        if critical:
            critical_pass = sum(1 for row in critical if row.get("status") == "PASSED") / len(critical)
            used["critical_pass_rate"] = critical_pass
            min_critical = float(policy.get("min_critical_pass_rate") or 1)
            if critical_pass < min_critical:
                failed.append(
                    {
                        "rule": "min_critical_pass_rate",
                        "actual": critical_pass,
                        "threshold": min_critical,
                    }
                )
                reasons.append("关键案例未全部通过")

    if source_service == "knowledge":
        recall = extract_rag_metric(metrics, "recall")
        mrr = extract_rag_metric(metrics, "mrr")
        ndcg = extract_rag_metric(metrics, "ndcg")
        used["recall"] = recall
        used["mrr"] = mrr
        used["ndcg"] = ndcg
        for key, actual in (("min_recall_at_k", recall), ("min_mrr", mrr), ("min_ndcg", ndcg)):
            threshold = policy.get(key)
            if threshold is None:
                continue
            if actual is None:
                return inconclusive(f"缺少 RAG 指标 {key}，不能判定通过")
            if actual < float(threshold):
                failed.append({"rule": key, "actual": actual, "threshold": float(threshold)})
                reasons.append(f"{key} 低于阈值")

    baseline = baseline_metrics or {}
    if baseline:
        base_rate = extract_pass_rate(baseline)
        if base_rate is not None:
            drop_points = base_rate - pass_rate
            relative = (pass_rate - base_rate) / base_rate if base_rate else None
            used["pass_rate_drop_points"] = drop_points
            used["pass_rate_relative_change"] = relative
            max_drop = policy.get("max_pass_rate_drop_points")
            if max_drop is not None and drop_points > float(max_drop):
                failed.append(
                    {
                        "rule": "max_pass_rate_drop_points",
                        "actual": drop_points,
                        "threshold": float(max_drop),
                        "note": "这是百分点，不是相对百分数",
                    }
                )
                reasons.append("通过率相对基线下降超过允许的百分点")
        cand_lat = extract_latency_ms(metrics)
        base_lat = extract_latency_ms(baseline)
        if cand_lat is not None and base_lat:
            ratio = cand_lat / base_lat
            used["latency_ratio"] = ratio
            max_ratio = float(policy.get("max_latency_regression_ratio") or 1.2)
            if ratio > max_ratio:
                failed.append(
                    {"rule": "max_latency_regression_ratio", "actual": ratio, "threshold": max_ratio}
                )
                reasons.append("延迟相对基线退化超过阈值")
        cand_tok = extract_tokens(metrics, actual_usage)
        base_tok = extract_tokens(baseline)
        if cand_tok is not None and base_tok:
            token_ratio = cand_tok / base_tok
            used["token_growth_ratio"] = token_ratio
            max_token = float(policy.get("max_token_growth_ratio") or 1.3)
            if token_ratio > max_token:
                failed.append(
                    {"rule": "max_token_growth_ratio", "actual": token_ratio, "threshold": max_token}
                )
                reasons.append("Token 相对基线增长超过阈值")

    if policy.get("security_must_pass"):
        if security_eval_passed is None:
            return inconclusive("安全评测未执行，不能判定通过")
        used["security_eval_passed"] = security_eval_passed
        if not security_eval_passed:
            failed.append({"rule": "security_must_pass", "actual": False, "threshold": True})
            reasons.append("安全评测未通过")

    status = "FAILED" if failed else "PASSED"
    return {
        "status": status,
        "reason": "；".join(reasons) if reasons else "达到质量门禁",
        "gates": policy,
        "metrics_used": used,
        "failed_rules": failed,
        "change_notes": {
            "percent_vs_percentage_points": (
                "相对百分数=(候选-基线)/基线；百分点=候选-基线。"
                "例如通过率 80%→75% 是下降 5 个百分点，相对下降 6.25%。"
            )
        },
    }


def apply_quality_gate(
    job: EvalJob,
    *,
    policy: dict[str, Any] | None = None,
    baseline: EvalJob | None = None,
    cases: list[EvalCaseResult] | None = None,
    security_eval_passed: bool | None = None,
    comparable: bool = True,
    incompatibility_reason: str | None = None,
) -> dict[str, Any]:
    """把纯函数结果写回评测任务。样本不足不得 PASSED。"""
    case_payload = None
    if cases is not None:
        case_payload = [
            {"status": row.status, "attribution_code": row.attribution_code} for row in cases
        ]
    result = evaluate_gate(
        job_status=job.status,
        source_service=job.source_service,
        metrics=job.summary_metrics or {},
        rules=policy if policy else None,
        baseline_metrics=(baseline.summary_metrics or {}) if baseline else None,
        case_results=case_payload,
        security_eval_passed=security_eval_passed,
        comparable=comparable,
        incompatibility_reason=incompatibility_reason,
        actual_usage=job.actual_usage or {},
    )
    job.gate_status = result["status"]
    job.gate_detail = result
    return result
