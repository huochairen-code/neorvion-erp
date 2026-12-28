"""评测对比、失败归因、回归案例与质量门禁。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients import copilot_client, knowledge_client
from app.core.exceptions import AppError
from app.core.redaction import redact
from app.models.evaluation import (
    EvalCaseResult,
    EvalComparison,
    EvalJob,
    EvalRegressionCase,
    EvalTarget,
)
from app.schemas.auth import PlatformPrincipal
from app.services.audit import AuditService
from app.services.quality_gate import DEFAULT_AGENT_RULES as DEFAULT_GATES
from app.services.quality_gate import apply_quality_gate

COPILOT_ATTR = {
    "INTENT": "INTENT_ERROR",
    "CONTEXT": "CONTEXT_ERROR",
    "SKILL": "SKILL_SELECTION_ERROR",
    "ROUTE": "AGENT_ROUTE_ERROR",
    "TOOL_SELECT": "TOOL_SELECTION_ERROR",
    "TOOL_ARGS": "TOOL_ARGUMENT_ERROR",
    "TOOL_FAIL": "TOOL_EXECUTION_FAILURE",
    "ANSWER": "FINAL_ANSWER_ERROR",
    "PERMISSION": "PERMISSION_DENIED",
    "TIMEOUT": "EXECUTION_TIMEOUT",
}

KNOWLEDGE_ATTR = {
    "MISSING_DOC": "DOCUMENT_MISSING",
    "CHUNK": "CHUNK_ISSUE",
    "QUERY": "QUERY_UNDERSTANDING_ERROR",
    "RECALL": "RECALL_FAILURE",
    "RANK": "RANKING_ISSUE",
    "RERANK": "RERANK_ISSUE",
    "CONTEXT": "CONTEXT_BUILD_ISSUE",
    "ANSWER": "ANSWER_ERROR",
    "CITATION": "CITATION_ERROR",
}


def attribute_copilot_case(item: dict[str, Any]) -> dict[str, str]:
    """根据真实字段做启发式归因。证据不足时返回 UNKNOWN。"""
    error = str(item.get("error_code") or "")
    reason = str(item.get("failure_reason") or item.get("error_message") or "").lower()
    assertions = item.get("assertion_results") or []
    names = " ".join(str(row.get("name") or "") for row in assertions).lower()
    if "403" in error or "permission" in reason or "denied" in names:
        return {"code": COPILOT_ATTR["PERMISSION"], "source": "AUTO"}
    if "timeout" in reason or error.endswith("408") or "timed_out" in reason:
        return {"code": COPILOT_ATTR["TIMEOUT"], "source": "AUTO"}
    if "intent" in names or "intent" in reason:
        return {"code": COPILOT_ATTR["INTENT"], "source": "AUTO"}
    if "skill" in names:
        return {"code": COPILOT_ATTR["SKILL"], "source": "AUTO"}
    if "tool" in names and ("argument" in names or "param" in reason):
        return {"code": COPILOT_ATTR["TOOL_ARGS"], "source": "AUTO"}
    if "tool" in names and ("select" in names or "wrong tool" in reason):
        return {"code": COPILOT_ATTR["TOOL_SELECT"], "source": "AUTO"}
    if "tool" in reason or item.get("tool_error"):
        return {"code": COPILOT_ATTR["TOOL_FAIL"], "source": "AUTO"}
    failed = [row for row in assertions if row.get("passed") is False]
    if failed:
        return {"code": COPILOT_ATTR["ANSWER"], "source": "AUTO"}
    if item.get("task_outcome") in {"FAILED", "ERROR"}:
        return {"code": "UNKNOWN", "source": "AUTO"}
    return {"code": "UNKNOWN", "source": "AUTO"}


def attribute_knowledge_case(item: dict[str, Any]) -> dict[str, str]:
    retrieval = item.get("retrieval_metrics") or {}
    generation = item.get("generation_metrics") or {}
    stages = item.get("stages") or {}
    recall = retrieval.get("recall")
    if recall == 0 or retrieval.get("hit_rate") == 0:
        return {"code": KNOWLEDGE_ATTR["RECALL"], "source": "AUTO"}
    if stages.get("RERANK", {}).get("status") == "FAILED":
        return {"code": KNOWLEDGE_ATTR["RERANK"], "source": "AUTO"}
    if generation.get("citation_validity") == 0 or generation.get("gold_citation_match") == 0:
        return {"code": KNOWLEDGE_ATTR["CITATION"], "source": "AUTO"}
    if item.get("error_message") or item.get("judge_error"):
        return {"code": KNOWLEDGE_ATTR["ANSWER"], "source": "AUTO"}
    return {"code": "UNKNOWN", "source": "AUTO"}


# apply_quality_gate 实现见 quality_gate.py。此处再导出以兼容 V2 测试。


class EvalGovernanceService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def compare(
        self,
        principal: PlatformPrincipal,
        tenant_ids: list[int],
        *,
        baseline_job_id: int,
        candidate_job_id: int,
    ) -> EvalComparison:
        baseline = await self.session.get(EvalJob, baseline_job_id)
        candidate = await self.session.get(EvalJob, candidate_job_id)
        if (
            baseline is None
            or candidate is None
            or baseline.tenant_id not in tenant_ids
            or candidate.tenant_id not in tenant_ids
        ):
            raise AppError("评测任务不存在或不可访问", code=40460, status_code=404)
        existing = await self.session.scalar(
            select(EvalComparison).where(
                EvalComparison.baseline_job_id == baseline.id,
                EvalComparison.candidate_job_id == candidate.id,
            )
        )
        comparable, reason = _compatibility(baseline, candidate)
        summary, case_diff, matched = await self._diff_cases(baseline, candidate)
        if existing is None:
            existing = EvalComparison(
                baseline_job_id=baseline.id,
                candidate_job_id=candidate.id,
                tenant_id=candidate.tenant_id,
                created_by=principal.user_id,
            )
            self.session.add(existing)
        existing.comparable = comparable
        existing.incompatibility_reason = reason
        existing.matched_case_count = matched
        existing.summary = summary
        existing.case_diff = case_diff
        await AuditService(self.session).write(
            principal,
            action="EVAL_COMPARED",
            target_type="eval_job",
            target_id=str(candidate.id),
            tenant_scope=[candidate.tenant_id],
            detail={"baseline_job_id": baseline.id, "comparable": comparable},
        )
        await self.session.commit()
        await self.session.refresh(existing)
        return existing

    async def list_comparisons(
        self, tenant_ids: list[int], page: int, page_size: int
    ) -> tuple[list[EvalComparison], int]:
        from sqlalchemy import func

        total = int(
            await self.session.scalar(
                select(func.count())
                .select_from(EvalComparison)
                .where(EvalComparison.tenant_id.in_(tenant_ids))
            )
            or 0
        )
        rows = list(
            (
                await self.session.scalars(
                    select(EvalComparison)
                    .where(EvalComparison.tenant_id.in_(tenant_ids))
                    .order_by(EvalComparison.id.desc())
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            ).all()
        )
        return rows, total

    async def create_regression(
        self,
        principal: PlatformPrincipal,
        tenant_ids: list[int],
        *,
        job_id: int | None,
        source_case_id: str | None,
        trace_id: str | None,
        target_id: int | None,
        question: str,
        failure_summary: str,
        expected: dict[str, Any] | None,
        expected_tools: list[str] | None,
        failure_reason: str | None,
        attribution_code: str | None,
    ) -> EvalRegressionCase:
        tenant_id = None
        source_service = "copilot"
        if job_id:
            job = await self.session.get(EvalJob, job_id)
            if job is None or job.tenant_id not in tenant_ids:
                raise AppError("评测任务不存在或不可访问", code=40460, status_code=404)
            tenant_id = job.tenant_id
            source_service = job.source_service
            if source_case_id:
                case = await self.session.scalar(
                    select(EvalCaseResult).where(
                        EvalCaseResult.job_id == job.id,
                        EvalCaseResult.source_case_id == source_case_id,
                    )
                )
                if case is not None:
                    expected = expected or case.expected
                    failure_reason = failure_reason or case.failure_reason
                    attribution_code = attribution_code or case.attribution_code
                    trace_id = trace_id or case.trace_id
                    source_case_id = case.source_case_id
        if tenant_id is None:
            if len(tenant_ids) != 1:
                raise AppError("创建回归案例时必须指定单个租户", code=40065, status_code=400)
            tenant_id = tenant_ids[0]
        if target_id:
            target = await self.session.get(EvalTarget, target_id)
            if target is None or target.tenant_id not in tenant_ids:
                raise AppError("评测对象不存在或不可访问", code=40461, status_code=404)
            source_service = target.source_service
        key_case = source_case_id or ""
        key_trace = trace_id or ""
        stmt = insert(EvalRegressionCase).values(
            tenant_id=tenant_id,
            source_service=source_service,
            target_id=target_id,
            source_case_id=key_case,
            source_trace_id=key_trace,
            question=redact(question)[:500],
            failure_summary=redact(failure_summary)[:500],
            expected=redact(expected or {}),
            expected_tools=list(expected_tools or []),
            failure_reason=failure_reason,
            attribution_code=attribution_code or "UNKNOWN",
            confirmation_status="DRAFT",
            created_by=principal.user_id,
        )
        stmt = stmt.on_conflict_do_nothing(constraint="uq_platform_eval_regression")
        await self.session.execute(stmt)
        row = await self.session.scalar(
            select(EvalRegressionCase).where(
                EvalRegressionCase.tenant_id == tenant_id,
                EvalRegressionCase.source_service == source_service,
                EvalRegressionCase.source_case_id == key_case,
                EvalRegressionCase.source_trace_id == key_trace,
            )
        )
        await AuditService(self.session).write(
            principal,
            action="EVAL_REGRESSION_DRAFT",
            target_type="eval_regression",
            target_id=str(row.id if row else 0),
            tenant_scope=[tenant_id],
        )
        await self.session.commit()
        if row is None:
            raise AppError("回归案例创建失败", code=50060, status_code=500)
        await self.session.refresh(row)
        return row

    async def confirm_regression(
        self,
        principal: PlatformPrincipal,
        tenant_ids: list[int],
        case_id: int,
        *,
        status: str,
        expected: dict[str, Any] | None = None,
        expected_tools: list[str] | None = None,
        expected_origin: str | None = None,
        promote: bool = False,
        freeze: bool = False,
    ) -> EvalRegressionCase:
        row = await self.session.get(EvalRegressionCase, case_id)
        if row is None or row.tenant_id not in tenant_ids:
            raise AppError("回归案例不存在或不可访问", code=40466, status_code=404)
        if status not in {"CONFIRMED", "REJECTED"}:
            raise AppError("确认状态无效", code=40066, status_code=400)
        if expected:
            row.expected = redact(expected)
        if expected_tools is not None:
            row.expected_tools = list(expected_tools)
        if expected_origin:
            if expected_origin not in {"EMPTY", "HUMAN", "LLM_ASSIST"}:
                raise AppError("预期结果来源无效", code=40067, status_code=400)
            row.expected_origin = expected_origin
        if status == "CONFIRMED":
            has_expected = bool(row.expected) or bool(row.expected_tools)
            if not has_expected:
                raise AppError("确认前必须补充预期结果或预期工具", code=40068, status_code=400)
            if row.expected_origin == "EMPTY":
                row.expected_origin = "HUMAN"
            if row.expected_origin == "LLM_ASSIST":
                extra = dict(row.expected or {})
                extra["origin"] = "LLM_ASSIST"
                extra["requires_human_confirm"] = True
                row.expected = extra
            from app.services.fix_lifecycle import can_transition_fix

            if (row.fix_status or "DISCOVERED") == "DISCOVERED" and can_transition_fix("DISCOVERED", "TRIAGED"):
                row.fix_status = "TRIAGED"
            if promote:
                await self._promote_to_dataset(row, freeze=freeze)
                if can_transition_fix(row.fix_status or "TRIAGED", "DATASET_READY"):
                    row.fix_status = "DATASET_READY"
        row.confirmation_status = status
        row.confirmed_by = principal.user_id
        row.confirmed_at = datetime.now(UTC)
        await AuditService(self.session).write(
            principal,
            action=f"EVAL_REGRESSION_{status}",
            target_type="eval_regression",
            target_id=str(row.id),
            tenant_scope=[row.tenant_id],
            detail={"promote": promote, "freeze": freeze, "expected_origin": row.expected_origin},
        )
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def _promote_to_dataset(self, row: EvalRegressionCase, *, freeze: bool) -> None:
        """把已确认案例写入租户自己的源数据集并可选冻结新版本。

        不把租户原文复制到全局数据集。冻结是新增版本，不改已冻结历史。
        """
        if row.target_id is None:
            raise AppError("确认并写入数据集时必须指定评测对象", code=40069, status_code=400)
        target = await self.session.get(EvalTarget, row.target_id)
        if target is None:
            raise AppError("评测对象不存在", code=40461, status_code=404)
        external_key = f"plat-{row.id}-{row.source_case_id or row.source_trace_id or 'case'}"[:96]
        if target.source_service == "copilot":
            await copilot_client.post(
                f"/api/v1/internal/platform/evaluation/datasets/{target.source_dataset_id}/cases",
                tenant_id=row.tenant_id,
                params={"actor_user_id": row.confirmed_by or row.created_by},
                json={
                    "external_key": external_key,
                    "case_type": row.source_kind or "regression",
                    "user_input": row.question or row.failure_summary,
                    "expected_behavior": row.expected or {"summary": row.failure_summary},
                    "expected_tools": {"required": list(row.expected_tools or [])},
                    "status": "READY",
                    "scenario_config": {
                        "source": "platform-regression",
                        "trace_id": row.source_trace_id,
                    },
                },
            )
            if freeze:
                version = await copilot_client.post(
                    f"/api/v1/internal/platform/evaluation/datasets/{target.source_dataset_id}/freeze",
                    tenant_id=row.tenant_id,
                    params={"actor_user_id": row.confirmed_by or row.created_by},
                )
                row.dataset_version_id = int(version.get("id") or version.get("version") or 0) or None
                target.current_version = int(version.get("id") or target.current_version or 0) or target.current_version
        elif target.source_service == "knowledge":
            await knowledge_client.post(
                f"/api/v1/internal/platform/evaluation/datasets/{target.source_dataset_id}/cases",
                tenant_id=row.tenant_id,
                params={"actor_user_id": row.confirmed_by or row.created_by},
                json={
                    "question": row.question or row.failure_summary,
                    "expected_answer": str((row.expected or {}).get("answer") or "") or None,
                    "external_key": external_key,
                    "tags": ["platform-regression", row.source_kind],
                    "needs_human_review": False,
                },
            )
            if freeze:
                version = await knowledge_client.post(
                    f"/api/v1/internal/platform/evaluation/datasets/{target.source_dataset_id}/freeze",
                    tenant_id=row.tenant_id,
                    params={"actor_user_id": row.confirmed_by or row.created_by},
                )
                row.dataset_version_id = int(version.get("version") or version.get("id") or 0) or None
                target.current_version = row.dataset_version_id or target.current_version
        else:
            raise AppError("该来源暂不支持自动写入数据集", code=40070, status_code=400)
        row.promoted_at = datetime.now(UTC)

    async def list_regression(
        self, tenant_ids: list[int], page: int, page_size: int
    ) -> tuple[list[EvalRegressionCase], int]:
        from sqlalchemy import func

        total = int(
            await self.session.scalar(
                select(func.count())
                .select_from(EvalRegressionCase)
                .where(EvalRegressionCase.tenant_id.in_(tenant_ids))
            )
            or 0
        )
        rows = list(
            (
                await self.session.scalars(
                    select(EvalRegressionCase)
                    .where(EvalRegressionCase.tenant_id.in_(tenant_ids))
                    .order_by(EvalRegressionCase.id.desc())
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            ).all()
        )
        return rows, total

    async def _diff_cases(self, baseline: EvalJob, candidate: EvalJob) -> tuple[dict[str, Any], dict[str, Any], int]:
        base_rows = list(
            (await self.session.scalars(select(EvalCaseResult).where(EvalCaseResult.job_id == baseline.id))).all()
        )
        cand_rows = list(
            (await self.session.scalars(select(EvalCaseResult).where(EvalCaseResult.job_id == candidate.id))).all()
        )
        base_map = {row.source_case_id: row for row in base_rows}
        cand_map = {row.source_case_id: row for row in cand_rows}
        matched = set(base_map) & set(cand_map)
        new_fail = []
        new_critical = []
        fixed = []
        still_fail = []
        still_pass = []
        details: dict[str, Any] = {}
        for key in matched:
            left = base_map[key]
            right = cand_map[key]
            category = "incomparable"
            if left.status == "PASSED" and right.status == "FAILED":
                new_fail.append(key)
                category = "new_failure"
                if right.hard_failed or right.attribution_code in {
                    "PERMISSION_DENIED",
                    "TOOL_SELECTION_ERROR",
                }:
                    new_critical.append(key)
            elif left.status == "FAILED" and right.status == "PASSED":
                fixed.append(key)
                category = "fixed"
            elif left.status == "FAILED" and right.status == "FAILED":
                still_fail.append(key)
                category = "still_failing"
            elif left.status == "PASSED" and right.status == "PASSED":
                still_pass.append(key)
                category = "still_passing"
            details[key] = _case_detail(left, right, category)
        not_run = sorted(set(base_map) - set(cand_map))
        unmatched = {
            "baseline_only": not_run,
            "candidate_only": sorted(set(cand_map) - set(base_map)),
            "not_run": not_run,
        }
        for key in not_run:
            details[key] = _case_detail(base_map[key], None, "not_run")
        for key in unmatched["candidate_only"]:
            details[key] = _case_detail(None, cand_map[key], "incomparable")
        left_report = baseline.engine_report if isinstance(baseline.engine_report, dict) else {}
        right_report = candidate.engine_report if isinstance(candidate.engine_report, dict) else {}
        dim_left = left_report.get("dimensions") if isinstance(left_report.get("dimensions"), dict) else {}
        dim_right = right_report.get("dimensions") if isinstance(right_report.get("dimensions"), dict) else {}
        dim_delta: dict[str, Any] = {}
        for key in sorted(set(dim_left) | set(dim_right)):
            a = (dim_left.get(key) or {}).get("pass_rate")
            b = (dim_right.get(key) or {}).get("pass_rate")
            dim_delta[key] = {
                "baseline": a,
                "candidate": b,
                "delta": (float(b) - float(a)) if a is not None and b is not None else None,
            }
        lat_left = left_report.get("latency") if isinstance(left_report.get("latency"), dict) else {}
        lat_right = right_report.get("latency") if isinstance(right_report.get("latency"), dict) else {}
        usage_left = baseline.actual_usage if isinstance(baseline.actual_usage, dict) else {}
        usage_right = candidate.actual_usage if isinstance(candidate.actual_usage, dict) else {}
        left_rate = left_report.get("pass_rate")
        right_rate = right_report.get("pass_rate")
        summary = {
            "matched": len(matched),
            "new_failures": len(new_fail),
            "new_critical_failures": len(new_critical),
            "fixed": len(fixed),
            "still_failing": len(still_fail),
            "still_passing": len(still_pass),
            "not_run": len(not_run),
            "pass_rate": {
                "baseline": left_rate,
                "candidate": right_rate,
                "delta": (float(right_rate) - float(left_rate)) if left_rate is not None and right_rate is not None else None,
            },
            "dimensions": dim_delta,
            "latency_ms": {
                "baseline_p50": lat_left.get("p50_ms"),
                "candidate_p50": lat_right.get("p50_ms"),
                "baseline_sample_size": lat_left.get("sample_size"),
                "candidate_sample_size": lat_right.get("sample_size"),
            },
            "usage": {"baseline": usage_left, "candidate": usage_right},
        }
        case_diff = {
            "new_failures": new_fail,
            "new_critical_failures": new_critical,
            "fixed": fixed,
            "still_failing": still_fail,
            "still_passing": still_pass,
            "not_run": not_run,
            "incomparable": unmatched["candidate_only"],
            "unmatched": unmatched,
            "cases": details,
        }
        return summary, case_diff, len(matched)


def _case_detail(left: EvalCaseResult | None, right: EvalCaseResult | None, category: str) -> dict[str, Any]:
    expected = (right.expected if right else None) or (left.expected if left else {}) or {}
    left_actual = (left.actual if left else {}) or {}
    right_actual = (right.actual if right else {}) or {}
    left_score = (left.dimension_scores if left else {}) or {}
    right_score = (right.dimension_scores if right else {}) or {}
    return {
        "category": category,
        "question": expected.get("question") or expected.get("user_input") or (left.source_case_id if left else right.source_case_id if right else ""),
        "expected": expected,
        "baseline_answer": left_actual.get("answer") or left_actual.get("output"),
        "candidate_answer": right_actual.get("answer") or right_actual.get("output"),
        "baseline_tools": left_actual.get("tools") or left_actual.get("tool_runs"),
        "candidate_tools": right_actual.get("tools") or right_actual.get("tool_runs"),
        "baseline_retrieval": left_actual.get("retrieval"),
        "candidate_retrieval": right_actual.get("retrieval"),
        "baseline_score": left.metrics if left else None,
        "candidate_score": right.metrics if right else None,
        "dimension_delta": {
            key: {
                "baseline": (left_score.get(key) or {}).get("score") if isinstance(left_score.get(key), dict) else left_score.get(key),
                "candidate": (right_score.get(key) or {}).get("score") if isinstance(right_score.get(key), dict) else right_score.get(key),
            }
            for key in sorted(set(left_score) | set(right_score))
        },
        "failure_reason": (right.failure_reason if right else None) or (left.failure_reason if left else None),
        "baseline_trace": left.trace_id if left else None,
        "candidate_trace": right.trace_id if right else None,
        "actual_model": right_actual.get("actual_model") or left_actual.get("actual_model"),
        "actual_prompt": right_actual.get("actual_prompt") or left_actual.get("actual_prompt"),
        "hard_failed": bool(right.hard_failed) if right else bool(left.hard_failed) if left else False,
    }


def _compatibility(baseline: EvalJob, candidate: EvalJob) -> tuple[bool, str | None]:
    if baseline.source_service != candidate.source_service:
        return False, "来源服务不同，不能直接比较"
    if baseline.source_dataset_id != candidate.source_dataset_id:
        return False, "数据集不同，不能直接比较"
    if baseline.dataset_content_hash and candidate.dataset_content_hash:
        if baseline.dataset_content_hash != candidate.dataset_content_hash:
            return False, "数据集内容哈希不同，只能比较重叠样本"
    left_verify = getattr(baseline, "verification_class", None) or "DETERMINISTIC"
    right_verify = getattr(candidate, "verification_class", None) or "DETERMINISTIC"
    if left_verify == "HISTORICAL_RESCORE" or right_verify == "HISTORICAL_RESCORE":
        if left_verify != right_verify:
            return False, "历史证据重评与真实候选评测不可直接比较"
    if baseline.execution_kind != candidate.execution_kind:
        return False, "评测模式不同，口径不可直接比较"
    left_scope = getattr(baseline, "coverage_scope", None) or "SOURCE"
    right_scope = getattr(candidate, "coverage_scope", None) or "SOURCE"
    if left_scope != right_scope:
        return False, "覆盖范围不同，结果可能不可直接比较"
    left_eval = getattr(baseline, "evaluator_versions", None) or {}
    right_eval = getattr(candidate, "evaluator_versions", None) or {}
    if left_eval and right_eval and left_eval != right_eval:
        return False, "评估器版本不同，结果可能不可直接比较"
    return True, None
