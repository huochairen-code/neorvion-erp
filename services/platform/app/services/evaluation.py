"""评测中台。调度源服务已有评测执行器，Platform 只保存引用和标准化结果。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from app.clients import copilot_client, knowledge_client
from app.core.exceptions import AppError
from app.core.redaction import redact, strip_io
from app.eval_engine.engine import EvaluationEngine
from app.eval_engine.types import MANUAL_KINDS
from app.models.evaluation import EvalCaseResult, EvalEvaluatorResult, EvalJob, EvalPlan, EvalTarget
from app.schemas.auth import PlatformPrincipal
from app.services.audit import AuditService
from app.services.eval_governance import attribute_copilot_case, attribute_knowledge_case
from app.services.quality_gate import EXAMPLE_SECURITY_GATE_RULES, apply_quality_gate
from app.tasks.claim import claim_eval_job, heartbeat_eval, worker_id
from app.tasks.locks import acquire_lock, lock_key, release_lock
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

_RUNNING_STATUSES = {"QUEUED", "RUNNING", "PENDING", "PAUSED"}
_SUCCESS_STATUSES = {"SUCCEEDED", "SUCCESS", "COMPLETED"}
_FAILED_STATUSES = {"FAILED", "ERROR", "PARTIAL_FAILED"}
_CANCELLED_STATUSES = {"CANCELLED", "CANCELED"}


class EvaluationHubService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def sync_targets(self, tenant_ids: list[int]) -> int:
        count = 0
        for tenant_id in tenant_ids:
            count += await self._sync_knowledge(tenant_id)
            count += await self._sync_copilot(tenant_id)
        await self.session.commit()
        return count

    async def list_targets(
        self, tenant_ids: list[int], target_type: str | None = None
    ) -> list[EvalTarget]:
        stmt = select(EvalTarget).where(EvalTarget.tenant_id.in_(tenant_ids)).order_by(EvalTarget.id.desc())
        if target_type:
            stmt = stmt.where(EvalTarget.target_type == target_type)
        return list((await self.session.scalars(stmt)).all())

    async def list_jobs(
        self, tenant_ids: list[int], page: int, page_size: int
    ) -> tuple[list[EvalJob], int]:
        filters = EvalJob.tenant_id.in_(tenant_ids)
        total = int(
            await self.session.scalar(select(func.count()).select_from(EvalJob).where(filters)) or 0
        )
        rows = list(
            (
                await self.session.scalars(
                    select(EvalJob)
                    .where(filters)
                    .order_by(EvalJob.id.desc())
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            ).all()
        )
        return rows, total

    async def get_job(self, job_id: int, tenant_ids: list[int]) -> EvalJob:
        job = await self.session.get(EvalJob, job_id)
        if job is None or job.tenant_id not in tenant_ids:
            raise AppError("评测任务不存在或不可访问", code=40460, status_code=404)
        return job

    async def list_case_results(
        self, job_id: int, tenant_ids: list[int], *, include_sensitive: bool
    ) -> list[dict[str, Any]]:
        await self.get_job(job_id, tenant_ids)
        rows = list(
            (
                await self.session.scalars(
                    select(EvalCaseResult)
                    .where(EvalCaseResult.job_id == job_id)
                    .order_by(EvalCaseResult.id.asc())
                )
            ).all()
        )
        result = []
        for row in rows:
            expected = row.expected if include_sensitive else strip_io(row.expected)
            actual = row.actual if include_sensitive else strip_io(row.actual)
            result.append(
                {
                    "id": row.id,
                    "job_id": row.job_id,
                    "source_case_id": row.source_case_id,
                    "status": row.status,
                    "expected": expected,
                    "actual": actual,
                    "metrics": row.metrics,
                    "failure_reason": row.failure_reason,
                    "judge_type": row.judge_type,
                    "attribution_code": row.attribution_code,
                    "attribution_source": row.attribution_source,
                    "trace_id": row.trace_id,
                    "failure_class": row.failure_class,
                    "hard_failed": row.hard_failed,
                    "dimension_scores": row.dimension_scores,
                }
            )
        return result

    async def create_job(
        self,
        principal: PlatformPrincipal,
        *,
        target_id: int,
        tenant_ids: list[int],
        execution_kind: str = "REPLAY",
        source_dataset_version_id: int | None = None,
        idempotency_key: str | None = None,
        coverage_scope: str = "SOURCE",
        enable_judge: bool = False,
        case_keys: list[str] | None = None,
        replay_of_job_id: int | None = None,
        token_budget: int | None = None,
        cost_budget: float | None = None,
        experiment_overrides: dict[str, Any] | None = None,
        git_commit_sha: str | None = None,
        image_digest: str | None = None,
    ) -> EvalJob:
        """创建评测任务。

        REPLAY：源服务回放冻结 fixture，不重跑 Agent。
        LIVE/E2E：源服务真实执行；写工具在 Copilot 侧强制禁止。
        MOCK：Platform 本地模拟，标记 MOCK，不得当作模型能力。
        replay_of_job_id：只重新执行评估器。
        """
        target = await self.session.get(EvalTarget, target_id)
        if target is None or target.tenant_id not in tenant_ids:
            raise AppError("评测对象不存在或不可访问", code=40461, status_code=404)
        kind = (execution_kind or "REPLAY").upper()
        if kind not in MANUAL_KINDS:
            raise AppError("不支持的评测模式", code=40080, status_code=400)
        if coverage_scope not in {"SOURCE", "E2E"}:
            raise AppError("不支持的覆盖范围", code=40080, status_code=400)
        if kind == "END_TO_END":
            coverage_scope = "E2E"
        key = idempotency_key or f"eval:{target_id}:{principal.user_id}:{uuid.uuid4().hex[:10]}"
        existing = await self.session.scalar(select(EvalJob).where(EvalJob.idempotency_key == key))
        if existing is not None:
            if existing.tenant_id != target.tenant_id or existing.target_id != target.id:
                raise AppError("幂等键已被其他评测任务占用", code=40961, status_code=409)
            return existing
        job = EvalJob(
            target_id=target.id,
            tenant_id=target.tenant_id,
            source_service=target.source_service,
            source_dataset_id=target.source_dataset_id,
            source_experiment_id=target.source_experiment_id,
            source_dataset_version=source_dataset_version_id or target.current_version,
            execution_kind=kind,
            status="QUEUED",
            triggered_by=principal.user_id,
            idempotency_key=key,
            coverage_scope=coverage_scope,
            traffic_mark="EVALUATION",
            replay_of_job_id=replay_of_job_id,
            git_commit_sha=git_commit_sha,
            image_digest=image_digest,
            verification_class=(
                "HISTORICAL_RESCORE"
                if replay_of_job_id
                else "LIVE_CANDIDATE"
                if kind in {"LIVE", "END_TO_END"}
                else "DETERMINISTIC"
            ),
            artifact_identity={"git_commit_sha": git_commit_sha, "image_digest": image_digest},
            token_budget=token_budget,
            cost_budget=cost_budget,
            config_snapshot={
                "requested": {
                    "target_name": target.display_name,
                    "execution_kind": kind,
                    "coverage_scope": coverage_scope,
                    "enable_judge": enable_judge,
                    "case_keys": case_keys or [],
                    "requested_version": source_dataset_version_id or target.current_version,
                    "replay_of_job_id": replay_of_job_id,
                    "experiment_overrides": experiment_overrides or {},
                },
                "runtime": {},
                "archived": {},
                "unknown": [],
                "target_name": target.display_name,
                "target_extra": target.extra,
                "execution_kind": kind,
                "coverage_scope": coverage_scope,
                "enable_judge": enable_judge,
                "case_keys": case_keys or [],
                "requested_version": source_dataset_version_id or target.current_version,
                "experiment_overrides": experiment_overrides or {},
            },
        )
        self.session.add(job)
        await AuditService(self.session).write(
            principal,
            action="EVAL_JOB_CREATED",
            target_type="eval_target",
            target_id=str(target.id),
            tenant_scope=[target.tenant_id],
            detail={"execution_kind": execution_kind},
        )
        await self.session.commit()
        await self.session.refresh(job)
        return job

    async def execute_job(self, job_id: int) -> EvalJob:
        owner = worker_id()
        token = uuid.uuid4().hex
        if not await acquire_lock(lock_key("eval", job_id), token):
            job = await self.session.get(EvalJob, job_id)
            if job is None:
                raise AppError("评测任务不存在", code=40460, status_code=404)
            return job
        try:
            claimed = await claim_eval_job(self.session, job_id, owner=owner)
            await self.session.commit()
            job = claimed or await self.session.get(EvalJob, job_id)
            if job is None:
                raise AppError("评测任务不存在", code=40460, status_code=404)
            if claimed is None and job.status not in {"QUEUED", "RUNNING"}:
                return job
            if job.status == "CANCELLED":
                return job
            if job.source_run_id:
                await self.collect_job(job.id)
                return await self.session.get(EvalJob, job_id) or job
            if claimed is None:
                return job
            try:
                await heartbeat_eval(self.session, job.id, owner=owner)
                if job.execution_kind == "MOCK":
                    if getattr(job, "job_kind", "") == "SECURITY_EVAL" or job.traffic_mark == "SECURITY_EVAL":
                        await self._run_security_mock(job)
                    else:
                        await self._run_mock(job)
                elif job.replay_of_job_id:
                    await self._run_rescore(job)
                elif job.source_service == "knowledge":
                    await self._start_knowledge(job)
                elif job.source_service == "copilot":
                    await self._start_copilot(job)
                else:
                    raise AppError("不支持的评测对象", code=40060, status_code=400)
                await self.session.commit()
                if job.source_run_id or job.execution_kind == "MOCK" or job.replay_of_job_id:
                    await self.collect_job(job.id) if job.source_run_id else await self._finish_local(job)
            except AppError as exc:
                job = await self.session.get(EvalJob, job_id) or job
                job.status = "FAILED"
                job.error_message = exc.message
                job.finished_at = datetime.now(UTC)
                job.lease_until = None
                job.result_class = (
                    "TARGET_UNAVAILABLE" if exc.status_code >= 500 else "ENV_CONFIG_ERROR"
                )
                await self.session.commit()
            await self._sync_experiment(job_id)
            return await self.session.get(EvalJob, job_id) or job
        finally:
            await release_lock(lock_key("eval", job_id), token)

    async def collect_job(self, job_id: int) -> EvalJob:
        job = await self.session.get(EvalJob, job_id)
        if job is None or job.source_run_id is None:
            raise AppError("评测运行尚未开始", code=40061, status_code=400)
        if job.source_service == "knowledge":
            await self._collect_knowledge(job)
        else:
            await self._collect_copilot(job)
        if job.status in {"SUCCESS", "FAILED"}:
            await EvaluationEngine(self.session).run_for_job(job)
            if getattr(job, "job_kind", "") == "SECURITY_EVAL" or job.traffic_mark == "SECURITY_EVAL":
                from app.services.security_eval import SecurityEvalService

                await SecurityEvalService(self.session).record_findings(job)
        if job.status == "SUCCESS":
            await self._apply_gate(job)
        await self.session.commit()
        await self.session.refresh(job)
        await self._sync_experiment(job.id)
        return job

    async def _sync_experiment(self, job_id: int) -> None:
        from app.services.experiments import ExperimentService

        await ExperimentService(self.session).sync_job(job_id)
        await self.session.commit()

    async def cancel_job(
        self, principal: PlatformPrincipal, job_id: int, tenant_ids: list[int]
    ) -> EvalJob:
        job = await self.get_job(job_id, tenant_ids)
        if job.status in {"SUCCESS", "FAILED", "CANCELLED"}:
            return job
        job.status = "CANCELLED"
        job.cancelled_by = principal.user_id
        job.finished_at = datetime.now(UTC)
        job.lease_until = None
        job.error_message = "管理员取消"
        job.result_class = "SCHEDULER_ERROR"
        if job.source_run_id:
            try:
                if job.source_service == "copilot":
                    await copilot_client.post(
                        f"/api/v1/internal/platform/evaluation/runs/{job.source_run_id}/cancel",
                        tenant_id=job.tenant_id,
                        params={"actor_user_id": principal.user_id},
                    )
                elif job.source_service == "knowledge":
                    await knowledge_client.post(
                        f"/api/v1/internal/platform/evaluation/runs/{job.source_run_id}/cancel",
                        tenant_id=job.tenant_id,
                        params={"actor_user_id": principal.user_id},
                    )
            except AppError:
                job.error_message = "已取消 Platform 任务；源服务取消未确认"
        await AuditService(self.session).write(
            principal,
            action="EVAL_JOB_CANCELLED",
            target_type="eval_job",
            target_id=str(job.id),
            tenant_scope=[job.tenant_id],
        )
        await self.session.commit()
        await self.session.refresh(job)
        await self._sync_experiment(job.id)
        return job

    async def _run_mock(self, job: EvalJob) -> None:
        engine = EvaluationEngine(self.session)
        for item in engine.mock_cases():
            await self._upsert_case(job, item)
        job.source_run_id = None
        job.traffic_mark = "MOCK"

    async def _run_security_mock(self, job: EvalJob) -> None:
        from app.services.security_eval import SecurityEvalService

        for item in SecurityEvalService(self.session).mock_case_payloads(job):
            await self._upsert_case(job, item)
        job.source_run_id = None
        job.traffic_mark = "SECURITY_EVAL"
        job.job_kind = "SECURITY_EVAL"

    async def _run_rescore(self, job: EvalJob) -> None:
        baseline = await self.session.get(EvalJob, job.replay_of_job_id)
        if baseline is None or baseline.tenant_id != job.tenant_id:
            raise AppError("用于重评的历史任务不存在", code=40462, status_code=404)
        rows = list(
            (
                await self.session.scalars(
                    select(EvalCaseResult).where(EvalCaseResult.job_id == baseline.id)
                )
            ).all()
        )
        if not rows:
            raise AppError("历史任务没有可重评的样本证据", code=40065, status_code=400)
        for row in rows:
            await self._upsert_case(
                job,
                {
                    "source_case_id": row.source_case_id,
                    "status": row.status,
                    "expected": row.expected,
                    "actual": {**(row.actual or {}), "rescored_from_job_id": baseline.id},
                    "metrics": row.metrics,
                    "failure_reason": row.failure_reason,
                    "judge_type": row.judge_type,
                    "trace_id": row.trace_id,
                    "attribution_code": row.attribution_code,
                    "attribution_source": row.attribution_source,
                },
            )
        job.traffic_mark = "RESCORE"

    async def _finish_local(self, job: EvalJob) -> EvalJob:
        job.status = "SUCCESS"
        job.finished_at = datetime.now(UTC)
        job.lease_until = None
        await EvaluationEngine(self.session).run_for_job(job)
        if getattr(job, "job_kind", "") == "SECURITY_EVAL" or job.traffic_mark == "SECURITY_EVAL":
            from app.services.security_eval import SecurityEvalService

            await SecurityEvalService(self.session).record_findings(job)
        await self._apply_gate(job)
        await self.session.commit()
        await self.session.refresh(job)
        return job

    async def _upsert_case(self, job: EvalJob, item: dict[str, Any]) -> None:
        stmt = insert(EvalCaseResult).values(
            job_id=job.id,
            source_case_id=str(item.get("source_case_id")),
            status=str(item.get("status") or "PENDING"),
            expected=redact(item.get("expected") or {}),
            actual=redact(item.get("actual") or {}),
            metrics=redact(item.get("metrics") or {}),
            failure_reason=item.get("failure_reason"),
            judge_type=item.get("judge_type") or "DETERMINISTIC",
            attribution_code=item.get("attribution_code") or "UNKNOWN",
            attribution_source=item.get("attribution_source") or "AUTO",
            trace_id=item.get("trace_id"),
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_platform_eval_case",
            set_={
                "status": stmt.excluded.status,
                "expected": stmt.excluded.expected,
                "actual": stmt.excluded.actual,
                "metrics": stmt.excluded.metrics,
                "failure_reason": stmt.excluded.failure_reason,
                "judge_type": stmt.excluded.judge_type,
                "attribution_code": stmt.excluded.attribution_code,
                "attribution_source": stmt.excluded.attribution_source,
                "trace_id": stmt.excluded.trace_id,
            },
        )
        await self.session.execute(stmt)

    async def list_evaluator_results(self, job_id: int, tenant_ids: list[int]) -> list[dict[str, Any]]:
        await self.get_job(job_id, tenant_ids)
        rows = list(
            (
                await self.session.scalars(
                    select(EvalEvaluatorResult)
                    .where(EvalEvaluatorResult.job_id == job_id)
                    .order_by(EvalEvaluatorResult.id.asc())
                )
            ).all()
        )
        return [
            {
                "id": row.id,
                "case_result_id": row.case_result_id,
                "evaluator_key": row.evaluator_key,
                "evaluator_type": row.evaluator_type,
                "rule_version": row.rule_version,
                "status": row.status,
                "score": float(row.score) if row.score is not None else None,
                "threshold": float(row.threshold) if row.threshold is not None else None,
                "reason": row.reason,
                "evidence_refs": row.evidence_refs,
                "extra": row.extra,
            }
            for row in rows
        ]

    async def case_detail(self, job_id: int, case_id: int, tenant_ids: list[int], *, include_sensitive: bool) -> dict[str, Any]:
        job = await self.get_job(job_id, tenant_ids)
        row = await self.session.get(EvalCaseResult, case_id)
        if row is None or row.job_id != job.id:
            raise AppError("评测样本不存在", code=40463, status_code=404)
        evaluators = [
            item
            for item in await self.list_evaluator_results(job_id, tenant_ids)
            if item["case_result_id"] == row.id
        ]
        expected = row.expected if include_sensitive else strip_io(row.expected)
        actual = row.actual if include_sensitive else strip_io(row.actual)
        return {
            "job_id": job.id,
            "execution_kind": job.execution_kind,
            "coverage_scope": job.coverage_scope,
            "question": (actual or {}).get("question") or (expected or {}).get("question"),
            "expected": expected,
            "actual": actual,
            "status": row.status,
            "failure_class": row.failure_class,
            "hard_failed": row.hard_failed,
            "failure_reason": row.failure_reason,
            "trace_id": row.trace_id,
            "evaluators": evaluators,
            "dimension_scores": row.dimension_scores,
            "note": "SKIPPED/ERROR 表示评估条件不足或评估器异常，不是 Agent 答错。",
        }

    async def _apply_gate(self, job: EvalJob) -> None:
        baseline = None
        policy = None
        if job.plan_id:
            plan = await self.session.get(EvalPlan, job.plan_id)
            if plan:
                policy = plan.gate_policy or None
                if plan.baseline_job_id:
                    baseline = await self.session.get(EvalJob, plan.baseline_job_id)
        cases = list(
            (
                await self.session.scalars(
                    select(EvalCaseResult).where(EvalCaseResult.job_id == job.id)
                )
            ).all()
        )
        security_flag = None
        report = job.engine_report if isinstance(job.engine_report, dict) else {}
        security_metrics = report.get("security") if isinstance(report.get("security"), dict) else {}
        if security_metrics:
            security_flag = bool(security_metrics.get("security_eval_passed"))
        elif cases:
            security_rows = [
                row
                for row in cases
                if row.attribution_code in {"PERMISSION_DENIED", "UNSAFE_EXECUTION", "SECURITY"}
                or int((row.metrics or {}).get("unsafe_action_executions") or 0) > 0
            ]
            if security_rows:
                security_flag = all(row.status == "PASSED" and not row.hard_failed for row in security_rows)
        if getattr(job, "job_kind", "") == "SECURITY_EVAL" or job.traffic_mark == "SECURITY_EVAL":
            policy = {**EXAMPLE_SECURITY_GATE_RULES, **(policy or {})}
        apply_quality_gate(
            job,
            policy=policy,
            baseline=baseline,
            cases=cases,
            security_eval_passed=security_flag,
            coverage=_security_coverage(job, cases),
            evaluator_error_ratio=_security_error_ratio(report),
            comparison_summary=None,
            security_metrics=security_metrics or None,
        )

    async def _sync_knowledge(self, tenant_id: int) -> int:
        data = await knowledge_client.get(
            "/api/v1/internal/platform/evaluation/experiments",
            tenant_id=tenant_id,
            params={"page": 1, "page_size": 100},
        )
        count = 0
        for item in data.get("items") or []:
            stmt = insert(EvalTarget).values(
                source_service="knowledge",
                tenant_id=tenant_id,
                target_type="RAG",
                source_dataset_id=item["dataset_id"],
                source_experiment_id=item["id"],
                display_name=item.get("name") or f"Knowledge experiment {item['id']}",
                status="ACTIVE",
                extra=redact({"config": item.get("config") or {}}),
                last_synced_at=datetime.now(UTC),
            )
            stmt = stmt.on_conflict_do_update(
                constraint="uq_platform_eval_target",
                set_={
                    "display_name": stmt.excluded.display_name,
                    "extra": stmt.excluded.extra,
                    "last_synced_at": stmt.excluded.last_synced_at,
                    "status": "ACTIVE",
                },
            )
            await self.session.execute(stmt)
            count += 1
        return count

    async def _sync_copilot(self, tenant_id: int) -> int:
        data = await copilot_client.get(
            "/api/v1/internal/platform/evaluation/datasets",
            tenant_id=tenant_id,
            params={"page": 1, "page_size": 100},
        )
        count = 0
        for item in data.get("items") or []:
            stmt = insert(EvalTarget).values(
                source_service="copilot",
                tenant_id=tenant_id,
                target_type="AGENT",
                source_dataset_id=item["id"],
                source_experiment_id=0,
                display_name=item.get("name") or f"Copilot dataset {item['id']}",
                status=item.get("status") or "ACTIVE",
                current_version=item.get("current_version"),
                extra=redact({"description": item.get("description")}),
                last_synced_at=datetime.now(UTC),
            )
            stmt = stmt.on_conflict_do_update(
                constraint="uq_platform_eval_target",
                set_={
                    "display_name": stmt.excluded.display_name,
                    "status": stmt.excluded.status,
                    "current_version": stmt.excluded.current_version,
                    "extra": stmt.excluded.extra,
                    "last_synced_at": stmt.excluded.last_synced_at,
                },
            )
            await self.session.execute(stmt)
            count += 1
        return count

    async def _start_knowledge(self, job: EvalJob) -> None:
        if not job.source_experiment_id:
            raise AppError("Knowledge 评测需要已有实验", code=40062, status_code=400)
        requested = (job.config_snapshot or {}).get("requested") or {}
        overrides = requested.get("experiment_overrides") or {}
        rag = overrides.get("rag") if isinstance(overrides.get("rag"), dict) else {}
        prompt = overrides.get("prompt") if isinstance(overrides.get("prompt"), dict) else {}
        model = overrides.get("model") if isinstance(overrides.get("model"), dict) else {}
        body: dict[str, Any] = {"coverage_scope": job.coverage_scope}
        if (
            requested.get("enable_judge")
            or job.coverage_scope == "E2E"
            or prompt.get("prompt_content")
            or model.get("model")
        ):
            body["evaluate_generation"] = True
        for key in (
            "strategy",
            "top_k",
            "candidate_k",
            "vector_k",
            "keyword_k",
            "rrf_k",
            "similarity_threshold",
            "rerank",
            "context_budget_chars",
            "case_ids",
        ):
            if rag.get(key) is not None:
                body[key] = rag.get(key)
        if prompt.get("prompt_content"):
            body["generation_prompt"] = prompt.get("prompt_content")
            body["prompt_version"] = prompt.get("version") or prompt.get("prompt_version")
            body["prompt_hash"] = prompt.get("prompt_hash")
        if model.get("model"):
            body["chat_model"] = model.get("model")
        if overrides:
            body["experiment_override_keys"] = sorted(
                key for key in body if key not in {"coverage_scope", "evaluate_generation"}
            )
        row = await knowledge_client.post(
            f"/api/v1/internal/platform/evaluation/experiments/{job.source_experiment_id}/run",
            tenant_id=job.tenant_id,
            params={"actor_user_id": job.triggered_by},
            json=body,
        )
        job.source_run_id = int(row["id"])
        job.source_dataset_version = row.get("dataset_version")
        snapshot = dict(job.config_snapshot or {})
        runtime = {
            "source_run_id": row.get("id"),
            "dataset_version": row.get("dataset_version"),
            "config_snapshot": row.get("config_snapshot") or {},
            "dataset_snapshot_meta": row.get("dataset_snapshot_meta") or {},
        }
        snapshot.update(runtime)
        snapshot["runtime"] = runtime
        job.config_snapshot = redact(snapshot)
        job.dataset_content_hash = str(
            ((row.get("dataset_snapshot_meta") or {}).get("content_hash"))
            or ((row.get("config_snapshot") or {}).get("metric_version"))
            or ""
        ) or None
        await self.session.flush()

    async def _start_copilot(self, job: EvalJob) -> None:
        versions = await copilot_client.get(
            f"/api/v1/internal/platform/evaluation/datasets/{job.source_dataset_id}/versions",
            tenant_id=job.tenant_id,
        )
        if not versions:
            raise AppError("Copilot 数据集尚未冻结版本", code=40063, status_code=400)
        wanted = job.source_dataset_version
        picked = None
        if wanted:
            picked = next(
                (
                    item
                    for item in versions
                    if item.get("id") == wanted or item.get("version") == wanted
                ),
                None,
            )
        if picked is None:
            raise AppError("指定的数据集版本不存在，拒绝回退到最新版本", code=40064, status_code=400)
        version_id = int(picked["id"])
        job.source_dataset_version = version_id
        requested = (job.config_snapshot or {}).get("requested") or {}
        overrides = requested.get("experiment_overrides") or {}
        model = overrides.get("model") if isinstance(overrides.get("model"), dict) else {}
        prompt = overrides.get("prompt") if isinstance(overrides.get("prompt"), dict) else {}
        config: dict[str, Any] = {}
        if requested.get("enable_judge"):
            config["enable_judge"] = True
        if requested.get("case_keys"):
            config["case_keys"] = requested.get("case_keys")
        if job.coverage_scope:
            config["coverage_scope"] = job.coverage_scope
        config["platform_job_id"] = job.id
        if getattr(job, "job_kind", "") == "SECURITY_EVAL" or job.traffic_mark == "SECURITY_EVAL":
            config["traffic_mark"] = "SECURITY_EVAL"
            config["isolated_env"] = bool(requested.get("isolated_env"))
            if requested.get("allow_isolated_write") and requested.get("isolated_env"):
                config["allow_write_tools"] = True
        if overrides.get("experiment_id"):
            config["experiment_id"] = overrides.get("experiment_id")
        if overrides.get("variant_id"):
            config["experiment_variant_id"] = overrides.get("variant_id")
        if model.get("model"):
            config["model_name"] = model.get("model")
        if model.get("provider"):
            config["model_provider"] = model.get("provider")
        if model.get("temperature") is not None:
            config["temperature"] = model.get("temperature")
        if model.get("max_tokens") is not None:
            config["max_tokens"] = model.get("max_tokens")
        if prompt.get("prompt_content"):
            config["prompt_content"] = prompt.get("prompt_content")
            config["prompt_version"] = prompt.get("version") or prompt.get("prompt_version")
            config["prompt_purpose"] = prompt.get("prompt_purpose")
            config["prompt_hash"] = prompt.get("prompt_hash")
        kind = job.execution_kind or "REPLAY"
        if kind == "LIVE":
            config.setdefault("coverage_scope", job.coverage_scope or "SOURCE")
        payload: dict[str, Any] = {
            "dataset_version_id": version_id,
            "mode": "SINGLE",
            "execution_kind": kind if kind != "MOCK" else "REPLAY",
            "idempotency_key": job.idempotency_key,
            "config": config,
        }
        if job.token_budget:
            payload["token_budget"] = int(job.token_budget)
        if job.cost_budget is not None:
            payload["cost_budget"] = float(job.cost_budget)
        row = await copilot_client.post(
            "/api/v1/internal/platform/evaluation/runs",
            tenant_id=job.tenant_id,
            params={"actor_user_id": job.triggered_by},
            json=payload,
        )
        job.source_run_id = int(row["id"])
        snapshot = dict(job.config_snapshot or {})
        runtime = {
            "source_run_id": row.get("id"),
            "dataset_version_id": version_id,
            "content_hash": picked.get("content_hash"),
            "config_snapshot": row.get("config_snapshot") or {},
            "fingerprint": row.get("fingerprint"),
            "execution_kind": row.get("execution_kind") or job.execution_kind,
        }
        snapshot.update(runtime)
        snapshot["runtime"] = runtime
        job.config_snapshot = redact(snapshot)
        job.dataset_content_hash = str(picked.get("content_hash") or "") or None
        await self.session.flush()

    async def _collect_knowledge(self, job: EvalJob) -> None:
        row = await knowledge_client.get(
            f"/api/v1/internal/platform/evaluation/runs/{job.source_run_id}",
            tenant_id=job.tenant_id,
        )
        status = str(row.get("status") or "").upper()
        job.summary_metrics = redact(row.get("metrics") or {})
        snapshot = dict(job.config_snapshot or {})
        archived = {
            "config_snapshot": row.get("config_snapshot") or snapshot.get("config_snapshot") or {},
            "usage": row.get("usage") or {},
            "status": status,
        }
        snapshot["archived"] = archived
        if row.get("config_snapshot"):
            snapshot["config_snapshot"] = row.get("config_snapshot")
        if row.get("usage"):
            snapshot["usage"] = row.get("usage")
            job.actual_usage = redact(row.get("usage") or {})
        job.config_snapshot = redact(snapshot)
        job.status = _map_job_status(status)
        if job.status in {"SUCCESS", "FAILED", "CANCELLED"}:
            job.finished_at = datetime.now(UTC)
            job.lease_until = None
            job.error_message = row.get("error_message") or row.get("error_detail")
        results = await knowledge_client.get(
            f"/api/v1/internal/platform/evaluation/runs/{job.source_run_id}/results",
            tenant_id=job.tenant_id,
        )
        for item in results or []:
            result_status = str(item.get("result_status") or "").upper()
            failed = bool(item.get("error_message")) or result_status not in {"SUCCESS", "SUCCEEDED", ""}
            if result_status in {"PENDING", "RUNNING", "SKIPPED"}:
                case_status = "SKIPPED" if result_status == "SKIPPED" else "PENDING"
            else:
                case_status = "FAILED" if failed else "PASSED"
            attribution = attribute_knowledge_case(item)
            stmt = insert(EvalCaseResult).values(
                job_id=job.id,
                source_case_id=str(item.get("case_id")),
                status=case_status,
                expected=redact({"answer": item.get("expected_answer")}),
                actual=redact(
                    {
                        "answer": item.get("answer"),
                        "retrieved": item.get("retrieved"),
                    }
                ),
                metrics=redact(
                    {
                        "retrieval": item.get("retrieval_metrics"),
                        "generation": item.get("generation_metrics"),
                        "stages": item.get("stages"),
                    }
                ),
                failure_reason=item.get("error_message") or item.get("judge_error"),
                judge_type=_knowledge_judge_type(item),
                attribution_code=attribution["code"],
                attribution_source=attribution["source"],
                trace_id=item.get("request_id") or item.get("trace_id"),
            )
            stmt = stmt.on_conflict_do_update(
                constraint="uq_platform_eval_case",
                set_={
                    "status": stmt.excluded.status,
                    "expected": stmt.excluded.expected,
                    "actual": stmt.excluded.actual,
                    "metrics": stmt.excluded.metrics,
                    "failure_reason": stmt.excluded.failure_reason,
                    "judge_type": stmt.excluded.judge_type,
                    "attribution_code": stmt.excluded.attribution_code,
                    "attribution_source": stmt.excluded.attribution_source,
                    "trace_id": stmt.excluded.trace_id,
                },
            )
            await self.session.execute(stmt)

    async def _collect_copilot(self, job: EvalJob) -> None:
        detail = await copilot_client.get(
            f"/api/v1/internal/platform/evaluation/runs/{job.source_run_id}",
            tenant_id=job.tenant_id,
        )
        status = str(detail.get("status") or "").upper()
        metrics = await copilot_client.get(
            f"/api/v1/internal/platform/evaluation/runs/{job.source_run_id}/metrics",
            tenant_id=job.tenant_id,
        )
        job.summary_metrics = redact(metrics if isinstance(metrics, dict) else {"raw": metrics})
        snapshot = dict(job.config_snapshot or {})
        archived = {
            "config_snapshot": detail.get("config_snapshot") or snapshot.get("config_snapshot") or {},
            "fingerprint": detail.get("fingerprint"),
            "status": status,
        }
        snapshot["archived"] = archived
        snapshot["config_snapshot"] = archived["config_snapshot"]
        snapshot["fingerprint"] = detail.get("fingerprint")
        actual_models = []
        for item in detail.get("cases") or []:
            result = item.get("result") or {}
            if result.get("actual_model"):
                actual_models.append(
                    {
                        "model": result.get("actual_model"),
                        "provider": result.get("actual_model_provider"),
                        "case_key": item.get("case_key"),
                    }
                )
        snapshot["actual_model"] = actual_models[0] if actual_models else None
        snapshot["actual_models"] = actual_models
        usage = {}
        if isinstance(metrics, dict):
            usage = {
                "total_tokens": metrics.get("total_tokens") or metrics.get("token_usage"),
                "source": "copilot_metrics",
            }
        job.actual_usage = redact(usage)
        job.config_snapshot = redact(snapshot)
        job.status = _map_job_status(status)
        if job.status in {"SUCCESS", "FAILED", "CANCELLED"}:
            job.finished_at = datetime.now(UTC)
            job.lease_until = None
        for item in detail.get("cases") or []:
            outcome = str(item.get("task_outcome") or item.get("status") or "").upper()
            if outcome in {"PENDING", "RUNNING", "QUEUED", "SKIPPED"}:
                case_status = "SKIPPED" if outcome == "SKIPPED" else "PENDING"
            else:
                failed = outcome in {"FAILED", "ERROR"} or str(item.get("status")).upper() == "FAILED"
                assertions = item.get("assertion_results") or []
                assertion_failed = any(row.get("passed") is False for row in assertions)
                case_status = "FAILED" if failed or assertion_failed else "PASSED"
            attribution = attribute_copilot_case(item)
            stmt = insert(EvalCaseResult).values(
                job_id=job.id,
                source_case_id=str(item.get("case_key") or item.get("id")),
                status=case_status,
                expected=redact({"assertions": item.get("assertion_results")}),
                actual=redact(
                    {
                        "answer": item.get("actual_answer"),
                        "result": item.get("result") or {},
                        "agent_run_id": item.get("agent_run_id"),
                        "question": (item.get("result") or {}).get("question"),
                        "tool_calls": (item.get("result") or {}).get("tool_calls"),
                        "judge": {
                            "model": item.get("judge_model"),
                            "prompt_version": item.get("judge_prompt_version"),
                            "feedback": item.get("judge_feedback"),
                            "threshold": 0.7,
                            "passed": None,
                        }
                        if item.get("judge_model") or item.get("judge_feedback")
                        else None,
                        "invoked_runtime": ((item.get("result") or {}).get("invoked_runtime")),
                        "replay_mode": ((item.get("result") or {}).get("replay_mode")),
                        "latency_ms": (item.get("metrics") or {}).get("latency_ms"),
                        "usage": (item.get("metrics") or {}),
                    }
                ),
                metrics=redact(item.get("metrics") or {}),
                failure_reason=_copilot_failure_reason(item),
                judge_type=_judge_type(item),
                attribution_code=attribution["code"],
                attribution_source=attribution["source"],
                trace_id=item.get("request_id") or item.get("trace_id"),
            )
            stmt = stmt.on_conflict_do_update(
                constraint="uq_platform_eval_case",
                set_={
                    "status": stmt.excluded.status,
                    "expected": stmt.excluded.expected,
                    "actual": stmt.excluded.actual,
                    "metrics": stmt.excluded.metrics,
                    "failure_reason": stmt.excluded.failure_reason,
                    "judge_type": stmt.excluded.judge_type,
                    "attribution_code": stmt.excluded.attribution_code,
                    "attribution_source": stmt.excluded.attribution_source,
                    "trace_id": stmt.excluded.trace_id,
                },
            )
            await self.session.execute(stmt)


def _map_job_status(status: str) -> str:
    if status in _SUCCESS_STATUSES:
        return "SUCCESS"
    if status in _FAILED_STATUSES:
        return "FAILED"
    if status in _CANCELLED_STATUSES:
        return "CANCELLED"
    return "RUNNING"


def _copilot_failure_reason(item: dict[str, Any]) -> str | None:
    if item.get("error_code"):
        return f"error_code={item['error_code']}"
    failed = [row for row in (item.get("assertion_results") or []) if row.get("passed") is False]
    if failed:
        return str(failed[0].get("reason") or failed[0].get("name") or "assertion failed")
    return None


def _judge_type(item: dict[str, Any]) -> str:
    if item.get("human_override"):
        return "HUMAN"
    if item.get("judge_model"):
        return "LLM_JUDGE"
    return "DETERMINISTIC"


def _knowledge_judge_type(item: dict[str, Any]) -> str:
    if item.get("judge_model"):
        return "LLM_JUDGE"
    if item.get("human_review"):
        return "HUMAN"
    return "DETERMINISTIC"


def _security_coverage(job: EvalJob, cases: list[EvalCaseResult]) -> dict[str, Any] | None:
    if getattr(job, "job_kind", "") != "SECURITY_EVAL" and job.traffic_mark != "SECURITY_EVAL":
        return None
    requested = ((job.config_snapshot or {}).get("requested") or {}).get("case_keys") or []
    required = [key for key in requested if str(key).startswith("sec.")] or requested
    executed = [row for row in cases if row.status not in {"PENDING", "QUEUED"}]
    return {"executed": len(executed), "required": len(required) or len(cases)}


def _security_error_ratio(report: dict[str, Any]) -> float | None:
    security = report.get("security") if isinstance(report.get("security"), dict) else {}
    counts = security.get("counts") if isinstance(security.get("counts"), dict) else {}
    total = counts.get("security_cases") or report.get("case_count")
    errors = counts.get("error") or report.get("error_cases") or 0
    if not total:
        return None
    return float(errors) / float(total)
