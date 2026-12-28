"""持续优化闭环：失败候选 ↔ 治理样本 ↔ 修复状态 ↔ 发布评估。不另起数据表。"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.models.evaluation import EvalComparison, EvalJob, EvalRegressionCase
from app.models.governance import QualityGateResult
from app.models.governance_data import GovernanceSample
from app.schemas.auth import PlatformPrincipal
from app.services.audit import AuditService
from app.services.failure_taxonomy import auto_eligible_for_sample
from app.services.fix_lifecycle import (
    assert_fix_transition,
    insufficient_resolve,
    verification_evidence_ok,
)
from app.services.governance_data import GovernanceDataService


class OptimizationLoopService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def overview(self, tenant_ids: list[int]) -> dict[str, Any]:
        if not tenant_ids:
            return _empty_overview(tenant_ids)
        pending_failures = int(
            await self.session.scalar(
                select(func.count())
                .select_from(EvalRegressionCase)
                .where(
                    EvalRegressionCase.tenant_id.in_(tenant_ids),
                    EvalRegressionCase.fix_status.in_({"DISCOVERED", "TRIAGED", "REOPENED"}),
                )
            )
            or 0
        )
        pending_review = int(
            await self.session.scalar(
                select(func.count())
                .select_from(GovernanceSample)
                .where(
                    GovernanceSample.tenant_id.in_(tenant_ids),
                    GovernanceSample.status.in_({"PENDING_LABEL", "LABELED", "PENDING_REVIEW"}),
                )
            )
            or 0
        )
        pending_verify = int(
            await self.session.scalar(
                select(func.count())
                .select_from(EvalRegressionCase)
                .where(
                    EvalRegressionCase.tenant_id.in_(tenant_ids),
                    EvalRegressionCase.fix_status.in_({"DATASET_READY", "FIXING"}),
                )
            )
            or 0
        )
        gate_failed = int(
            await self.session.scalar(
                select(func.count())
                .select_from(QualityGateResult)
                .where(
                    QualityGateResult.tenant_id.in_(tenant_ids),
                    QualityGateResult.status.in_({"FAILED", "INCONCLUSIVE"}),
                )
            )
            or 0
        )
        verified = int(
            await self.session.scalar(
                select(func.count())
                .select_from(EvalRegressionCase)
                .where(
                    EvalRegressionCase.tenant_id.in_(tenant_ids),
                    EvalRegressionCase.fix_status.in_({"VERIFIED", "RELEASED"}),
                )
            )
            or 0
        )
        return {
            "tenant_ids": tenant_ids,
            "pending_failures": pending_failures,
            "pending_review": pending_review,
            "pending_verify": pending_verify,
            "gate_failed": gate_failed,
            "verified": verified,
            "empty": not any([pending_failures, pending_review, pending_verify, gate_failed, verified]),
        }

    async def convert_to_sample(
        self,
        principal: PlatformPrincipal,
        tenant_ids: list[int],
        case_id: int,
        *,
        force: bool = False,
    ) -> GovernanceSample:
        row = await self.session.get(EvalRegressionCase, case_id)
        if row is None or row.tenant_id not in tenant_ids:
            raise AppError("回归案例不存在或不可访问", code=40466, status_code=404)
        from_eval_loop = str(row.source_kind or "").endswith("_EVAL")
        if from_eval_loop and not force:
            raise AppError("评测回路失败不得自动转入样本池，避免死循环", code=40990, status_code=409)
        if not auto_eligible_for_sample(row.failure_class or "AI_CAPABILITY", from_eval_loop=from_eval_loop) and not force:
            raise AppError(
                f"{row.failure_class} 类失败默认不进入正式回归样本，需人工确认后强制转入",
                code=40991,
                status_code=409,
            )
        if row.sample_id:
            sample = await self.session.get(GovernanceSample, row.sample_id)
            if sample is not None:
                return sample
        snapshot = {
            "user_question": row.question,
            "assistant_answer": row.actual_answer,
            "expected_answer": (row.expected or {}).get("answer") or "",
            "trace_id": row.source_trace_id,
            "run_id": row.source_run_id,
            "source_kind": row.source_kind,
            "source_record_id": f"regression:{row.id}",
            "failure_class": row.failure_class,
            "runtime_versions": row.runtime_versions,
            "evidence": row.evidence,
        }
        sample = await GovernanceDataService(self.session)._upsert_sample(
            tenant_id=row.tenant_id,
            source_service=row.source_service,
            source_kind=_sample_source_kind(row.source_kind, row.failure_class),
            sample_kind="RAG" if row.source_service == "knowledge" else "COPILOT",
            source_record_id=f"regression:{row.id}",
            snapshot=snapshot,
            created_by=principal.user_id,
            trace_id=row.source_trace_id or None,
            run_id=row.source_run_id,
        )
        sample.severity = row.severity or "MEDIUM"
        sample.is_critical = bool(row.is_critical)
        sample.dataset_kind = row.dataset_kind or "REGULAR"
        sample.regression_case_id = row.id
        sample.expected_behavior = row.expected_behavior or row.expected or {}
        sample.business_tags = list(row.business_tags or [])
        sample.occurrence_count = int(row.occurrence_count or 1)
        row.sample_id = sample.id
        if row.fix_status == "DISCOVERED":
            row.fix_status = assert_fix_transition(row.fix_status, "TRIAGED")
        await AuditService(self.session).write(
            principal,
            action="OPT_CONVERT_SAMPLE",
            target_type="eval_regression",
            target_id=str(row.id),
            tenant_scope=[row.tenant_id],
            detail={"sample_id": sample.id},
        )
        await self.session.commit()
        await self.session.refresh(sample)
        return sample

    async def patch_case(
        self,
        principal: PlatformPrincipal,
        tenant_ids: list[int],
        case_id: int,
        payload: dict[str, Any],
    ) -> EvalRegressionCase:
        row = await self.session.get(EvalRegressionCase, case_id)
        if row is None or row.tenant_id not in tenant_ids:
            raise AppError("回归案例不存在或不可访问", code=40466, status_code=404)
        if payload.get("fix_status"):
            target = str(payload["fix_status"]).upper()
            if insufficient_resolve(str(payload.get("resolve_event") or "")):
                raise AppError("关闭告警、撤销点踩、单次实验或 Mock 通过不能标记为已解决", code=40090, status_code=400)
            row.fix_status = assert_fix_transition(row.fix_status or "DISCOVERED", target)
        for key in (
            "severity",
            "root_cause",
            "is_critical",
            "dataset_kind",
            "fix_task_ref",
            "experiment_id",
        ):
            if key in payload and payload[key] is not None:
                setattr(row, key, payload[key])
        if payload.get("expected_behavior") is not None:
            row.expected_behavior = payload["expected_behavior"]
        if payload.get("business_tags") is not None:
            row.business_tags = list(payload["business_tags"])
        if payload.get("runtime_versions") is not None:
            row.runtime_versions = payload["runtime_versions"]
        await AuditService(self.session).write(
            principal,
            action="OPT_CASE_PATCHED",
            target_type="eval_regression",
            target_id=str(row.id),
            tenant_scope=[row.tenant_id],
            detail=payload,
        )
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def mark_verified(
        self,
        principal: PlatformPrincipal,
        tenant_ids: list[int],
        case_id: int,
        evidence: dict[str, Any],
    ) -> EvalRegressionCase:
        row = await self.session.get(EvalRegressionCase, case_id)
        if row is None or row.tenant_id not in tenant_ids:
            raise AppError("回归案例不存在或不可访问", code=40466, status_code=404)
        ok, reason = verification_evidence_ok(evidence)
        if not ok:
            raise AppError(reason, code=40091, status_code=400)
        job = await self.session.get(EvalJob, int(evidence["eval_job_id"]))
        if job is None or job.tenant_id not in tenant_ids:
            raise AppError("验证评测任务不存在或不可访问", code=40460, status_code=404)
        if job.verification_class == "HISTORICAL_RESCORE" or job.replay_of_job_id:
            raise AppError("历史证据重评不能证明修复已生效", code=40092, status_code=400)
        row.verified_job_id = job.id
        row.verified_commit_sha = evidence.get("git_commit_sha") or job.git_commit_sha
        row.fix_status = assert_fix_transition(row.fix_status or "FIXING", "VERIFIED")
        await AuditService(self.session).write(
            principal,
            action="OPT_CASE_VERIFIED",
            target_type="eval_regression",
            target_id=str(row.id),
            tenant_scope=[row.tenant_id],
            detail={"eval_job_id": job.id, "git_commit_sha": row.verified_commit_sha},
        )
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def link_experiment(
        self,
        principal: PlatformPrincipal,
        tenant_ids: list[int],
        case_id: int,
        experiment_id: int,
    ) -> EvalRegressionCase:
        row = await self.patch_case(
            principal, tenant_ids, case_id, {"experiment_id": experiment_id, "fix_status": "FIXING"}
        )
        return row

    async def mark_released_for_sha(self, git_commit_sha: str, tenant_id: int) -> int:
        rows = list(
            (
                await self.session.scalars(
                    select(EvalRegressionCase).where(
                        EvalRegressionCase.tenant_id == tenant_id,
                        EvalRegressionCase.fix_status == "VERIFIED",
                        EvalRegressionCase.verified_commit_sha == git_commit_sha,
                    )
                )
            ).all()
        )
        for row in rows:
            row.fix_status = assert_fix_transition("VERIFIED", "RELEASED")
        return len(rows)


def regression_out(row: EvalRegressionCase) -> dict[str, Any]:
    return {
        "id": row.id,
        "tenant_id": row.tenant_id,
        "source_service": row.source_service,
        "question": row.question,
        "failure_summary": row.failure_summary,
        "confirmation_status": row.confirmation_status,
        "attribution_code": row.attribution_code,
        "source_trace_id": row.source_trace_id,
        "source_kind": row.source_kind,
        "detection_basis": row.detection_basis,
        "expected_origin": row.expected_origin,
        "occurrence_count": row.occurrence_count,
        "security_event_id": row.security_event_id,
        "dataset_version_id": row.dataset_version_id,
        "failure_class": row.failure_class,
        "first_seen_at": row.first_seen_at.isoformat() if row.first_seen_at else None,
        "last_seen_at": row.last_seen_at.isoformat() if row.last_seen_at else None,
        "severity": row.severity,
        "root_cause": row.root_cause,
        "is_critical": row.is_critical,
        "dataset_kind": row.dataset_kind,
        "fix_status": row.fix_status,
        "sample_id": row.sample_id,
        "experiment_id": row.experiment_id,
        "verified_job_id": row.verified_job_id,
        "verified_commit_sha": row.verified_commit_sha,
        "fix_task_ref": row.fix_task_ref,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _sample_source_kind(source_kind: str, failure_class: str) -> str:
    mapping = {
        "USER_FEEDBACK": "USER_FEEDBACK",
        "RUNTIME": "AGENT_FAILURE",
        "TRACE": "TRACE_MANUAL",
        "SECURITY": "AGENT_FAILURE",
        "EVAL_CASE": "EVAL_FAILURE",
        "EVAL_CASE_EVAL": "EVAL_FAILURE",
    }
    if failure_class == "SECURITY":
        return "AGENT_FAILURE"
    return mapping.get(source_kind, "MANUAL_IMPORT")


def _empty_overview(tenant_ids: list[int]) -> dict[str, Any]:
    return {
        "tenant_ids": tenant_ids,
        "pending_failures": 0,
        "pending_review": 0,
        "pending_verify": 0,
        "gate_failed": 0,
        "verified": 0,
        "empty": True,
    }


def comparison_for_experiment(comparison: EvalComparison) -> dict[str, Any]:
    return {
        "id": comparison.id,
        "baseline_job_id": comparison.baseline_job_id,
        "candidate_job_id": comparison.candidate_job_id,
        "comparable": comparison.comparable,
        "incompatibility_reason": comparison.incompatibility_reason,
        "summary": comparison.summary,
        "case_diff": comparison.case_diff,
        "note": "实验结果通过不代表当前待发布代码已经通过，正式发布仍需验证对应候选版本。",
    }
