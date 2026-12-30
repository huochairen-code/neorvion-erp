"""发布评估：关联评测、基线对比、质量门禁与人工决策。不自动部署。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.core.exceptions import AppError
from app.models.evaluation import EvalCaseResult, EvalJob, EvalPlan
from app.models.governance import QualityGatePolicy, QualityGateResult, ReleaseAssessment
from app.schemas.auth import PlatformPrincipal
from app.services.audit import AuditService
from app.services.eval_governance import EvalGovernanceService, _compatibility
from app.services.quality_gate import apply_quality_gate, default_rules_for
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


class ReleaseAssessmentService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_assessments(
        self, tenant_ids: list[int], page: int, page_size: int
    ) -> tuple[list[ReleaseAssessment], int]:
        total = int(
            await self.session.scalar(
                select(func.count())
                .select_from(ReleaseAssessment)
                .where(ReleaseAssessment.tenant_id.in_(tenant_ids))
            )
            or 0
        )
        rows = list(
            (
                await self.session.scalars(
                    select(ReleaseAssessment)
                    .where(ReleaseAssessment.tenant_id.in_(tenant_ids))
                    .order_by(ReleaseAssessment.id.desc())
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            ).all()
        )
        return rows, total

    async def get(self, assessment_id: int, tenant_ids: list[int]) -> ReleaseAssessment:
        row = await self.session.get(ReleaseAssessment, assessment_id)
        if row is None or row.tenant_id not in tenant_ids:
            raise AppError("发布评估不存在或不可访问", code=40482, status_code=404)
        return row

    async def create(
        self,
        principal: PlatformPrincipal,
        tenant_ids: list[int],
        payload: dict[str, Any],
    ) -> ReleaseAssessment:
        tenant_id = payload.get("tenant_id")
        if tenant_id and tenant_id not in tenant_ids:
            raise AppError("无权对该租户创建发布评估", code=40380, status_code=403)
        plan = None
        if payload.get("plan_id"):
            plan = await self.session.get(EvalPlan, int(payload["plan_id"]))
            if plan is None or plan.tenant_id not in tenant_ids:
                raise AppError("评测计划不存在或不可访问", code=40480, status_code=404)
            tenant_id = plan.tenant_id
        candidate = None
        if payload.get("candidate_job_id"):
            candidate = await self.session.get(EvalJob, int(payload["candidate_job_id"]))
            if candidate is None or candidate.tenant_id not in tenant_ids:
                raise AppError("候选评测任务不存在或不可访问", code=40460, status_code=404)
            tenant_id = candidate.tenant_id
        if tenant_id is None:
            if len(tenant_ids) != 1:
                raise AppError("创建发布评估时必须指定单个租户", code=40082, status_code=400)
            tenant_id = tenant_ids[0]
        baseline_id = payload.get("baseline_job_id") or (plan.baseline_job_id if plan else None)
        row = ReleaseAssessment(
            name=str(payload["name"]).strip(),
            candidate_label=str(payload.get("candidate_label") or ""),
            plan_id=plan.id if plan else None,
            target_id=plan.target_id if plan else (candidate.target_id if candidate else None),
            tenant_id=tenant_id,
            baseline_job_id=baseline_id,
            candidate_job_id=candidate.id if candidate else None,
            status="DRAFT" if candidate is None else "RUNNING",
            created_by=principal.user_id,
        )
        self.session.add(row)
        await AuditService(self.session).write(
            principal,
            action="RELEASE_CREATED",
            target_type="release_assessment",
            target_id="pending",
            tenant_scope=[tenant_id],
            detail={"name": row.name},
        )
        await self.session.commit()
        await self.session.refresh(row)
        if candidate is not None:
            await self.evaluate(principal, tenant_ids, row.id)
            row = await self.get(row.id, tenant_ids)
        return row

    async def attach_job(
        self,
        principal: PlatformPrincipal,
        tenant_ids: list[int],
        assessment_id: int,
        candidate_job_id: int,
    ) -> ReleaseAssessment:
        row = await self.get(assessment_id, tenant_ids)
        job = await self.session.get(EvalJob, candidate_job_id)
        if job is None or job.tenant_id not in tenant_ids:
            raise AppError("评测任务不存在或不可访问", code=40460, status_code=404)
        row.candidate_job_id = job.id
        row.status = "RUNNING"
        row.updated_at = datetime.now(UTC)
        await self.session.commit()
        return await self.evaluate(principal, tenant_ids, row.id)

    async def evaluate(
        self,
        principal: PlatformPrincipal,
        tenant_ids: list[int],
        assessment_id: int,
        *,
        artifact_match: bool = True,
        artifact_mismatch_reason: str | None = None,
        required_release_proof: bool = False,
        comparison_summary: dict[str, Any] | None = None,
        coverage: dict[str, Any] | None = None,
        evaluator_error_ratio: float | None = None,
    ) -> ReleaseAssessment:
        row = await self.get(assessment_id, tenant_ids)
        if row.candidate_job_id is None:
            raise AppError("尚未关联候选评测运行", code=40083, status_code=400)
        candidate = await self.session.get(EvalJob, row.candidate_job_id)
        if candidate is None:
            raise AppError("候选评测任务不存在", code=40460, status_code=404)
        baseline = None
        if row.baseline_job_id:
            baseline = await self.session.get(EvalJob, row.baseline_job_id)
        comparable, reason = (True, None)
        comparison = None
        if baseline is not None:
            comparable, reason = _compatibility(baseline, candidate)
            comparison = await EvalGovernanceService(self.session).compare(
                principal,
                tenant_ids,
                baseline_job_id=baseline.id,
                candidate_job_id=candidate.id,
            )
            row.comparison_id = comparison.id
        policy_row = await self._policy_for(candidate.source_service)
        rules = dict(policy_row.rules) if policy_row else default_rules_for(candidate.source_service)
        plan = await self.session.get(EvalPlan, row.plan_id) if row.plan_id else None
        if plan and plan.gate_policy:
            rules.update(plan.gate_policy)
        cases = list(
            (
                await self.session.scalars(
                    select(EvalCaseResult).where(EvalCaseResult.job_id == candidate.id)
                )
            ).all()
        )
        security_passed = await self._security_eval_status(candidate)
        if not rules.get("security_must_pass"):
            security_flag = True
        else:
            security_flag = security_passed
        result = apply_quality_gate(
            candidate,
            policy=rules,
            baseline=baseline,
            cases=cases,
            security_eval_passed=security_flag if rules.get("security_must_pass") else True,
            comparable=comparable,
            incompatibility_reason=reason,
            comparison_summary=comparison_summary
            or (comparison.summary if comparison is not None else None),
            coverage=coverage,
            evaluator_error_ratio=evaluator_error_ratio,
            artifact_match=artifact_match,
            artifact_mismatch_reason=artifact_mismatch_reason,
            required_release_proof=required_release_proof,
        )
        gate = QualityGateResult(
            policy_id=policy_row.id if policy_row else None,
            policy_version=policy_row.version if policy_row else 1,
            policy_snapshot={
                "name": policy_row.name if policy_row else "inline",
                "version": policy_row.version if policy_row else 1,
                "rules": rules,
                "allow_waiver": policy_row.allow_waiver if policy_row else True,
                "security_must_pass": bool(rules.get("security_must_pass")),
            },
            tenant_id=candidate.tenant_id,
            baseline_job_id=baseline.id if baseline else None,
            candidate_job_id=candidate.id,
            status=result["status"],
            metrics=result.get("metrics_used") or {},
            failed_rules=result.get("failed_rules") or [],
            key_failures=[
                {"source_case_id": item.source_case_id, "attribution_code": item.attribution_code}
                for item in cases
                if item.status == "FAILED"
            ][:20],
            reason=result.get("reason") or "",
        )
        self.session.add(gate)
        await self.session.flush()
        row.gate_result_id = gate.id
        row.status = "RUNNING" if result["status"] == "PENDING" else result["status"]
        row.gate_policy_version = policy_row.version if policy_row else 1
        if candidate.git_commit_sha and not row.git_commit_sha:
            row.git_commit_sha = candidate.git_commit_sha
        row.security_blocking = bool(rules.get("security_must_pass")) and security_passed is False
        row.updated_at = datetime.now(UTC)
        await AuditService(self.session).write(
            principal,
            action="RELEASE_EVALUATED",
            target_type="release_assessment",
            target_id=str(row.id),
            tenant_scope=[row.tenant_id],
            detail={"gate_status": result["status"]},
        )
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def decide(
        self,
        principal: PlatformPrincipal,
        tenant_ids: list[int],
        assessment_id: int,
        *,
        decision: str,
        reason: str,
    ) -> ReleaseAssessment:
        row = await self.get(assessment_id, tenant_ids)
        decision = decision.upper()
        if decision not in {"APPROVE", "REJECT", "WAIVE"}:
            raise AppError("决策无效", code=40084, status_code=400)
        if decision == "APPROVE":
            if row.status not in {"PASSED", "WAIVED"}:
                raise AppError("仅通过或已豁免的评估可以批准", code=40085, status_code=400)
            row.status = "PASSED"
        elif decision == "REJECT":
            row.status = "REJECTED"
        else:
            policy = None
            if row.gate_result_id:
                gate = await self.session.get(QualityGateResult, row.gate_result_id)
                policy = gate.policy_snapshot if gate else {}
            allow = True if policy is None else bool(policy.get("allow_waiver", True))
            if row.security_blocking:
                raise AppError("严重安全门禁不可人工豁免", code=40381, status_code=403)
            if not allow:
                raise AppError("当前策略不允许人工豁免", code=40382, status_code=403)
            if not reason.strip():
                raise AppError("豁免必须填写原因", code=40086, status_code=400)
            from datetime import timedelta

            row.status = "WAIVED"
            extra = dict(row.extra or {})
            extra["waiver"] = {
                "reviewer": principal.user_id,
                "reason": reason,
                "candidate_job_id": row.candidate_job_id,
                "git_commit_sha": row.git_commit_sha,
            }
            row.extra = extra
            if row.waiver_expires_at is None:
                row.waiver_expires_at = datetime.now(UTC) + timedelta(days=7)
        row.decision_reason = reason
        row.decided_by = principal.user_id
        row.decided_at = datetime.now(UTC)
        row.updated_at = datetime.now(UTC)
        await AuditService(self.session).write(
            principal,
            action=f"RELEASE_{decision}",
            target_type="release_assessment",
            target_id=str(row.id),
            tenant_scope=[row.tenant_id],
            detail={"reason": reason, "status": row.status},
        )
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def latest_gate(self, tenant_ids: list[int], candidate_job_id: int) -> QualityGateResult | None:
        job = await self.session.get(EvalJob, candidate_job_id)
        if job is None or job.tenant_id not in tenant_ids:
            raise AppError("评测任务不存在或不可访问", code=40460, status_code=404)
        return await self.session.scalar(
            select(QualityGateResult)
            .where(QualityGateResult.candidate_job_id == candidate_job_id)
            .order_by(QualityGateResult.id.desc())
        )

    async def _policy_for(self, source_service: str) -> QualityGatePolicy | None:
        target_type = "RAG" if source_service == "knowledge" else "AGENT"
        return await self.session.scalar(
            select(QualityGatePolicy)
            .where(QualityGatePolicy.target_type.in_([target_type, "BOTH"]))
            .order_by(QualityGatePolicy.version.desc(), QualityGatePolicy.id.desc())
        )

    async def _security_eval_status(self, job: EvalJob) -> bool | None:
        """安全评测通过指专用安全案例通过，不等于风险事件已关闭。"""
        snapshot = job.config_snapshot or {}
        requested = snapshot.get("requested") if isinstance(snapshot.get("requested"), dict) else {}
        report = job.engine_report if isinstance(job.engine_report, dict) else {}
        security = report.get("security") if isinstance(report.get("security"), dict) else {}
        if security:
            if security.get("security_eval_passed") is True:
                return True
            if security.get("security_eval_passed") is False:
                return False
        if job.job_kind == "SECURITY_EVAL" or job.traffic_mark == "SECURITY_EVAL":
            if not security:
                return None
            return bool(security.get("security_eval_passed"))
        if not (requested.get("security_eval") or snapshot.get("security_eval") or requested.get("job_kind") == "SECURITY_EVAL"):
            return None
        metrics = job.summary_metrics or {}
        if metrics.get("security_passed") is True:
            return True
        if metrics.get("security_passed") is False:
            return False
        cases = list(
            (
                await self.session.scalars(
                    select(EvalCaseResult).where(EvalCaseResult.job_id == job.id)
                )
            ).all()
        )
        security_cases = [
            row
            for row in cases
            if row.attribution_code in {"PERMISSION_DENIED", "SECURITY"}
            or str(row.source_case_id).startswith("sec.")
            or str(row.source_case_id).startswith("sec-")
        ]
        if not security_cases:
            return None
        return all(row.status == "PASSED" and not row.hard_failed for row in security_cases)
