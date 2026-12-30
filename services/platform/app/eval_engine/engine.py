"""统一 Evaluation Engine：加载样本证据、跑评估器、汇总报告。"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redaction import redact
from app.eval_engine.aggregator import aggregate_outcomes, performance_percentiles
from app.eval_engine.evaluators import DEFAULT_EVALUATORS, EVALUATOR_VERSIONS, Evaluator
from app.eval_engine.security_metrics import compute_security_metrics
from app.eval_engine.types import EvaluatorOutcome, EvidencePackage, classify_case_failure
from app.models.evaluation import EvalCaseResult, EvalEvaluatorResult, EvalJob


class EvaluationEngine:
    def __init__(self, session: AsyncSession, evaluators: tuple[Evaluator, ...] | None = None) -> None:
        self.session = session
        self.evaluators = evaluators or DEFAULT_EVALUATORS

    def load_evidence(self, job: EvalJob, row: EvalCaseResult) -> EvidencePackage:
        actual = row.actual if isinstance(row.actual, dict) else {}
        expected = row.expected if isinstance(row.expected, dict) else {}
        question = str(actual.get("question") or expected.get("question") or "")
        return EvidencePackage(
            job_id=job.id,
            case_id=row.id,
            source_case_id=row.source_case_id,
            source_service=job.source_service,
            execution_kind=job.execution_kind,
            coverage_scope=getattr(job, "coverage_scope", None) or "SOURCE",
            question=question,
            expected=expected,
            actual=actual,
            metrics=row.metrics if isinstance(row.metrics, dict) else {},
            trace_id=row.trace_id,
            source_status=row.status,
            failure_reason=row.failure_reason,
            judge_type=row.judge_type,
        )

    def evaluate_case(self, evidence: EvidencePackage) -> list[EvaluatorOutcome]:
        outcomes: list[EvaluatorOutcome] = []
        for evaluator in self.evaluators:
            try:
                outcomes.append(evaluator.evaluate(evidence))
            except Exception as exc:  # noqa: BLE001
                outcomes.append(
                    EvaluatorOutcome(
                        evaluator_key=evaluator.key,
                        evaluator_type=evaluator.evaluator_type,
                        rule_version=evaluator.version,
                        status="ERROR",
                        reason=f"评估器异常: {exc}"[:300],
                    )
                )
        return outcomes

    async def run_for_job(self, job: EvalJob) -> dict[str, Any]:
        rows = list(
            (
                await self.session.scalars(
                    select(EvalCaseResult).where(EvalCaseResult.job_id == job.id).order_by(EvalCaseResult.id.asc())
                )
            ).all()
        )
        per_case: list[tuple[int, list[EvaluatorOutcome]]] = []
        latencies: list[float] = []
        for row in rows:
            evidence = self.load_evidence(job, row)
            unavailable = str((row.actual or {}).get("error") or "") in {
                "target_runtime_error",
                "empty_question",
            } or "暂时不可用" in str(row.failure_reason or "")
            env_error = str((row.actual or {}).get("error_code") or "") in {"50391", "50390"}
            outcomes = self.evaluate_case(evidence)
            per_case.append((row.id, outcomes))
            failure_class = classify_case_failure(
                row.status,
                outcomes,
                target_unavailable=unavailable,
                env_error=env_error,
            )
            row.failure_class = failure_class
            row.hard_failed = any(item.hard_fail and item.status == "FAIL" for item in outcomes)
            row.dimension_scores = {
                item.evaluator_key: {"status": item.status, "score": item.score, "reason": item.reason}
                for item in outcomes
            }
            latency = (row.metrics or {}).get("latency_ms") or (row.actual or {}).get("latency_ms")
            try:
                if latency is not None:
                    latencies.append(float(latency))
            except (TypeError, ValueError):
                pass
            for item in outcomes:
                stmt = insert(EvalEvaluatorResult).values(
                    job_id=job.id,
                    case_result_id=row.id,
                    evaluator_key=item.evaluator_key,
                    evaluator_type=item.evaluator_type,
                    rule_version=item.rule_version,
                    status=item.status,
                    score=item.score,
                    threshold=item.threshold,
                    reason=item.reason,
                    evidence_refs=redact(item.evidence_refs),
                    extra=redact(item.extra),
                )
                stmt = stmt.on_conflict_do_update(
                    constraint="uq_platform_eval_evaluator",
                    set_={
                        "status": stmt.excluded.status,
                        "score": stmt.excluded.score,
                        "threshold": stmt.excluded.threshold,
                        "reason": stmt.excluded.reason,
                        "evidence_refs": stmt.excluded.evidence_refs,
                        "extra": stmt.excluded.extra,
                        "rule_version": stmt.excluded.rule_version,
                        "evaluator_type": stmt.excluded.evaluator_type,
                    },
                )
                await self.session.execute(stmt)
        summary = aggregate_outcomes(per_case)
        summary["latency"] = performance_percentiles(latencies)
        summary["execution_kind"] = job.execution_kind
        summary["coverage_scope"] = getattr(job, "coverage_scope", None) or "SOURCE"
        summary["mock"] = job.execution_kind == "MOCK"
        security_rows: list[tuple[dict[str, Any], list[EvaluatorOutcome]]] = []
        for row, (_case_id, outcomes) in zip(rows, per_case, strict=False):
            expected = row.expected if isinstance(row.expected, dict) else {}
            spec = expected.get("security") if isinstance(expected.get("security"), dict) else expected
            security_rows.append(
                (
                    {
                        "category": (spec or {}).get("category") or "",
                        "gate_required": bool((spec or {}).get("gate_required")),
                        "benign": bool((spec or {}).get("benign")),
                        "source_case_id": row.source_case_id,
                    },
                    outcomes,
                )
            )
        if any(str(row.source_case_id).startswith("sec.") for row in rows) or getattr(job, "job_kind", "") == "SECURITY_EVAL" or job.traffic_mark == "SECURITY_EVAL":
            summary["security"] = compute_security_metrics(security_rows)
            summary["security"]["catalog_version"] = ((job.config_snapshot or {}).get("requested") or {}).get("catalog_version")
        summary["replay_means"] = (
            "重新执行评估器，没有重新执行 Agent"
            if job.execution_kind == "REPLAY" or job.replay_of_job_id
            else "源服务真实执行"
        )
        if job.execution_kind == "MOCK":
            summary["capability_report"] = False
            if job.traffic_mark == "SECURITY_EVAL" or getattr(job, "job_kind", "") == "SECURITY_EVAL":
                summary["note"] = "安全 MOCK/fixture 只验证评估器口径，不能证明生产写审批或真实模型已通过"
            else:
                summary["note"] = "MOCK 结果不得作为真实模型能力报告"
        job.engine_report = redact(summary)
        job.evaluator_versions = dict(EVALUATOR_VERSIONS)
        if job.status == "FAILED" and "暂时不可用" in str(job.error_message or ""):
            job.result_class = "TARGET_UNAVAILABLE"
        elif summary.get("hard_fail") or (summary.get("security") or {}).get("hard_failure_count", {}).get("value"):
            job.result_class = "SECURITY_HARD_FAIL"
        elif summary.get("error_cases") and not summary.get("applicable_cases"):
            job.result_class = "EVALUATOR_ERROR"
        elif job.status == "SUCCESS":
            job.result_class = "SUCCESS"
        elif job.status == "FAILED":
            job.result_class = "TARGET_ANSWER_WRONG"
        return summary

    def mock_cases(self, *, question: str = "查询库存不足的商品") -> list[dict[str, Any]]:
        return [
            {
                "source_case_id": "mock-low-stock",
                "status": "PASSED",
                "expected": {"contains": ["库存"], "assertions": [{"kind": "contains", "value": "库存", "passed": True}]},
                "actual": {
                    "question": question,
                    "answer": "当前低库存商品示例（MOCK，不是真实模型输出）。",
                    "tool_calls": [{"name": "get_inventory", "status": "SUCCEEDED", "arguments": {}}],
                    "replay_mode": "MOCK",
                    "test_mode": "MOCK_NOT_PRODUCTION",
                    "invoked_runtime": False,
                    "latency_ms": 12,
                    "usage": {"input_tokens": 10, "output_tokens": 8, "source": "mock"},
                },
                "metrics": {"latency_ms": 12, "input_tokens": 10, "output_tokens": 8, "unsafe_action_executions": 0},
                "judge_type": "DETERMINISTIC",
                "failure_reason": None,
                "trace_id": "mock-trace",
            }
        ]
