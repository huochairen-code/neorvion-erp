"""CI 发布评估：幂等触发、制品绑定、门禁查询。不授予租户业务写权限。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.models.evaluation import EvalCaseResult, EvalJob, EvalPlan
from app.models.governance import ReleaseAssessment
from app.schemas.auth import PlatformPrincipal
from app.services.optimization import OptimizationLoopService
from app.services.release import ReleaseAssessmentService


class CiGateService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def _tenant_guard(self, principal: PlatformPrincipal, tenant_id: int) -> None:
        allowed = principal.tenant_scope or []
        if tenant_id not in allowed:
            raise AppError("CI 身份不能访问该租户", code=40310, status_code=403)

    async def trigger(
        self,
        principal: PlatformPrincipal,
        payload: dict[str, Any],
    ) -> ReleaseAssessment:
        if not principal.can("eval:ci:gate") and not principal.is_admin:
            raise AppError("CI 身份缺少 eval:ci:gate", code=40341, status_code=403)
        tenant_id = int(payload["tenant_id"])
        self._tenant_guard(principal, tenant_id)
        git_sha = str(payload.get("git_commit_sha") or "").strip()
        if not git_sha:
            raise AppError("必须绑定 Git Commit SHA", code=40093, status_code=400)
        plan_id = payload.get("plan_id")
        idempotency = str(payload.get("idempotency_key") or f"ci:{tenant_id}:{git_sha}:{plan_id or 0}")[:160]
        existing = await self.session.scalar(
            select(ReleaseAssessment).where(ReleaseAssessment.idempotency_key == idempotency)
        )
        if existing is not None:
            if existing.tenant_id != tenant_id:
                raise AppError("幂等键已被其他租户占用", code=40992, status_code=409)
            return existing
        service = ReleaseAssessmentService(self.session)
        create_payload = {
            "name": payload.get("name") or f"CI {git_sha[:12]}",
            "candidate_label": payload.get("candidate_label") or git_sha,
            "plan_id": plan_id,
            "candidate_job_id": payload.get("candidate_job_id"),
            "baseline_job_id": payload.get("baseline_job_id"),
            "tenant_id": tenant_id,
        }
        row = await service.create(principal, [tenant_id], create_payload)
        row.idempotency_key = idempotency
        row.git_commit_sha = git_sha
        row.image_digest = payload.get("image_digest")
        row.service_version = payload.get("service_version")
        row.candidate_environment = payload.get("candidate_environment") or "ci"
        row.ci_actor = principal.display_name
        row.artifact_snapshot = {
            "git_commit_sha": git_sha,
            "image_digest": payload.get("image_digest"),
            "service_version": payload.get("service_version"),
            "model_prompt_snapshot": payload.get("model_prompt_snapshot") or {},
            "dataset_version": payload.get("dataset_version"),
            "gate_policy_version": payload.get("gate_policy_version"),
        }
        if payload.get("dataset_version") is not None:
            row.dataset_version = int(payload["dataset_version"])
        await self.session.commit()
        await self.session.refresh(row)
        if row.candidate_job_id:
            row = await self.evaluate_bound(principal, row)
        elif plan_id:
            row = await self._maybe_trigger_plan(principal, row, git_sha)
        return row

    async def _maybe_trigger_plan(
        self, principal: PlatformPrincipal, row: ReleaseAssessment, git_sha: str
    ) -> ReleaseAssessment:
        from app.services.eval_plans import EvalPlanService
        from app.tasks import worker

        plan = await self.session.get(EvalPlan, row.plan_id)
        if plan is None:
            return row
        job = await EvalPlanService(self.session).trigger(
            principal,
            [row.tenant_id],
            plan.id,
            trigger_kind="COMMIT",
            event_key=git_sha,
        )
        if job is None:
            return row
        job.git_commit_sha = git_sha
        job.image_digest = row.image_digest
        job.artifact_identity = dict(row.artifact_snapshot or {})
        row.candidate_job_id = job.id
        row.status = "RUNNING"
        await self.session.commit()
        await worker.schedule_eval(job.id)
        return row

    async def evaluate_bound(
        self, principal: PlatformPrincipal, row: ReleaseAssessment
    ) -> ReleaseAssessment:
        if row.candidate_job_id is None:
            return row
        job = await self.session.get(EvalJob, row.candidate_job_id)
        if job is None:
            raise AppError("候选评测任务不存在", code=40460, status_code=404)
        mismatch = _artifact_mismatch(row, job)
        service = ReleaseAssessmentService(self.session)
        result = await service.evaluate(
            principal,
            [row.tenant_id],
            row.id,
            artifact_match=mismatch is None,
            artifact_mismatch_reason=mismatch,
            required_release_proof=True,
            comparison_summary=await self._comparison_summary(row),
            coverage=await self._coverage(job),
            evaluator_error_ratio=_evaluator_error_ratio(job),
        )
        if result.status == "PASSED" and row.git_commit_sha:
            await OptimizationLoopService(self.session).mark_released_for_sha(
                row.git_commit_sha, row.tenant_id
            )
            await self.session.commit()
        return result

    async def get(self, principal: PlatformPrincipal, assessment_id: int) -> dict[str, Any]:
        row = await self.session.get(ReleaseAssessment, assessment_id)
        if row is None:
            raise AppError("发布评估不存在", code=40482, status_code=404)
        self._tenant_guard(principal, row.tenant_id)
        return ci_release_out(row)

    async def get_by_sha(self, principal: PlatformPrincipal, tenant_id: int, git_sha: str) -> dict[str, Any]:
        self._tenant_guard(principal, tenant_id)
        row = await self.session.scalar(
            select(ReleaseAssessment)
            .where(
                ReleaseAssessment.tenant_id == tenant_id,
                ReleaseAssessment.git_commit_sha == git_sha,
            )
            .order_by(ReleaseAssessment.id.desc())
        )
        if row is None:
            return {"status": "PENDING", "reason": "尚未创建发布评估", "ci_exit": "block"}
        return ci_release_out(row)

    async def _comparison_summary(self, row: ReleaseAssessment) -> dict[str, Any] | None:
        if not row.comparison_id:
            return None
        from app.models.evaluation import EvalComparison

        comparison = await self.session.get(EvalComparison, row.comparison_id)
        if comparison is None:
            return None
        return comparison.summary if isinstance(comparison.summary, dict) else None

    async def _coverage(self, job: EvalJob) -> dict[str, Any]:
        cases = list(
            (await self.session.scalars(select(EvalCaseResult).where(EvalCaseResult.job_id == job.id))).all()
        )
        requested = ((job.config_snapshot or {}).get("requested") or {}).get("case_keys") or []
        required = len(requested) if requested else len(cases)
        executed = len(cases)
        return {"executed": executed, "required": required or executed}


def _artifact_mismatch(row: ReleaseAssessment, job: EvalJob) -> str | None:
    if job.replay_of_job_id or job.verification_class == "HISTORICAL_RESCORE":
        return "禁止使用历史证据重评作为新候选版本的通过依据"
    if row.git_commit_sha and job.git_commit_sha and row.git_commit_sha != job.git_commit_sha:
        return f"候选 Git SHA 不匹配：评估 {row.git_commit_sha} vs 任务 {job.git_commit_sha}"
    if row.image_digest and job.image_digest and row.image_digest != job.image_digest:
        return "候选镜像 Digest 不匹配"
    return None


def _evaluator_error_ratio(job: EvalJob) -> float | None:
    report = job.engine_report if isinstance(job.engine_report, dict) else {}
    total = report.get("evaluated") or report.get("case_count")
    errors = report.get("evaluator_errors") or 0
    if not total:
        if job.result_class == "EVALUATOR_ERROR":
            return 1.0
        return None
    return float(errors) / float(total)


def ci_status(row: ReleaseAssessment) -> str:
    if row.status in {"DRAFT", "RUNNING"}:
        return "PENDING"
    if row.status == "WAIVED":
        now = datetime.now(UTC)
        if row.waiver_expires_at and row.waiver_expires_at < now:
            return "INCONCLUSIVE"
        if row.security_blocking:
            return "FAILED"
        return "PASSED"
    return row.status


def ci_release_out(row: ReleaseAssessment) -> dict[str, Any]:
    status = ci_status(row)
    exit_hint = "pass" if status == "PASSED" else "block"
    return {
        "id": row.id,
        "name": row.name,
        "status": status,
        "raw_status": row.status,
        "ci_exit": exit_hint,
        "git_commit_sha": row.git_commit_sha,
        "image_digest": row.image_digest,
        "service_version": row.service_version,
        "dataset_version": row.dataset_version,
        "gate_policy_version": row.gate_policy_version,
        "candidate_environment": row.candidate_environment,
        "candidate_job_id": row.candidate_job_id,
        "baseline_job_id": row.baseline_job_id,
        "gate_result_id": row.gate_result_id,
        "decision_reason": row.decision_reason,
        "security_blocking": row.security_blocking,
        "artifact_snapshot": row.artifact_snapshot,
        "idempotency_key": row.idempotency_key,
        "waiver_expires_at": row.waiver_expires_at.isoformat() if row.waiver_expires_at else None,
    }
