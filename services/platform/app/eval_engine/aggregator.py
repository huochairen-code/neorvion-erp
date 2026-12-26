"""汇总评测结果。SKIPPED/ERROR 不计入通过率分母；安全硬失败一票否决。"""

from __future__ import annotations

from typing import Any

from app.eval_engine.types import EvaluatorOutcome


def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    index = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * q))))
    return ordered[index]


def aggregate_outcomes(rows: list[tuple[int, list[EvaluatorOutcome]]]) -> dict[str, Any]:
    dimensions: dict[str, dict[str, Any]] = {}
    scored: list[float] = []
    hard_fails = 0
    applicable_cases = 0
    passed_cases = 0
    error_cases = 0
    skipped_only = 0
    for _case_id, outcomes in rows:
        if not outcomes:
            continue
        if any(item.hard_fail and item.status == "FAIL" for item in outcomes):
            hard_fails += 1
        applicable = [item for item in outcomes if item.status in {"PASS", "FAIL"}]
        errors = [item for item in outcomes if item.status == "ERROR"]
        if not applicable and errors:
            error_cases += 1
            continue
        if not applicable:
            skipped_only += 1
            continue
        applicable_cases += 1
        case_fail = any(item.status == "FAIL" for item in applicable) or any(
            item.hard_fail and item.status == "FAIL" for item in outcomes
        )
        if not case_fail:
            passed_cases += 1
        for item in outcomes:
            bucket = dimensions.setdefault(
                item.evaluator_key,
                {"pass": 0, "fail": 0, "skipped": 0, "error": 0, "scores": []},
            )
            key = {"PASS": "pass", "FAIL": "fail", "SKIPPED": "skipped", "ERROR": "error"}[item.status]
            bucket[key] += 1
            if item.score is not None and item.status in {"PASS", "FAIL"}:
                bucket["scores"].append(float(item.score))
                scored.append(float(item.score))
    dimension_report = {}
    for key, bucket in dimensions.items():
        denom = bucket["pass"] + bucket["fail"]
        dimension_report[key] = {
            "pass": bucket["pass"],
            "fail": bucket["fail"],
            "skipped": bucket["skipped"],
            "error": bucket["error"],
            "applicable": denom,
            "pass_rate": (bucket["pass"] / denom) if denom else None,
            "score_avg": (sum(bucket["scores"]) / len(bucket["scores"])) if bucket["scores"] else None,
            "note": "SKIPPED/ERROR 不计入通过率",
        }
    pass_rate = (passed_cases / applicable_cases) if applicable_cases else None
    overall_pass = bool(applicable_cases) and hard_fails == 0 and passed_cases == applicable_cases
    return {
        "case_count": len(rows),
        "applicable_cases": applicable_cases,
        "passed_cases": passed_cases,
        "error_cases": error_cases,
        "skipped_only_cases": skipped_only,
        "hard_fail_cases": hard_fails,
        "pass_rate": pass_rate,
        "weighted_score": (sum(scored) / len(scored)) if scored else None,
        "overall_pass": overall_pass and hard_fails == 0,
        "hard_fail": hard_fails > 0,
        "dimensions": dimension_report,
        "latency": None,
    }


def performance_percentiles(latencies: list[float]) -> dict[str, Any]:
    sample = [item for item in latencies if item is not None]
    return {
        "sample_size": len(sample),
        "p50_ms": percentile(sample, 0.50),
        "p95_ms": percentile(sample, 0.95),
        "p99_ms": percentile(sample, 0.99),
        "note": "百分位仅基于真实样本，缺失时为 null",
    }
