"""评测中台。调度源服务已有评测执行器，Platform 只保存引用和标准化结果。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients import copilot_client, knowledge_client
from app.core.exceptions import AppError
from app.core.redaction import redact, strip_io
from app.schemas.auth import PlatformPrincipal
from app.services.audit import AuditService
from app.models.evaluation import EvalCaseResult, EvalJob, EvalPlan, EvalTarget
from app.services.eval_governance import attribute_copilot_case, attribute_knowledge_case
from app.services.quality_gate import apply_quality_gate
from app.services.schedule import reject_live_kind
from app.tasks.claim import claim_eval_job, heartbeat_eval, worker_id
from app.tasks.locks import acquire_lock, lock_key, release_lock

_RUNNING_STATUSES = {"QUEUED", "RUNNING", "PENDING", "PAUSED", "PARTIAL_FAILED"}
_SUCCESS_STATUSES = {"SUCCEEDED", "SUCCESS", "COMPLETED"}
_FAILED_STATUSES = {"FAILED", "ERROR"}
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
    ) -> EvalJob:
        """创建评测任务并调用源服务真实执行器。

        Knowledge：POST experiments/{id}/run。
        Copilot：POST evaluations/runs，默认 REPLAY，safety_write_tools 在源服务硬编码为 False。
        """
        target = await self.session.get(EvalTarget, target_id)
        if target is None or target.tenant_id not in tenant_ids:
            raise AppError("评测对象不存在或不可访问", code=40461, status_code=404)
        live_error = reject_live_kind(execution_kind)
        if live_error and execution_kind == "END_TO_END":
            raise AppError(live_error, code=40080, status_code=400)
        if execution_kind not in {"REPLAY", "SELECTOR_LIVE", "INTENT_LIVE"}:
            raise AppError("不支持的评测模式", code=40080, status_code=400)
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
            execution_kind=execution_kind,
            status="QUEUED",
            triggered_by=principal.user_id,
            idempotency_key=key,
            config_snapshot={
                "requested": {
                    "target_name": target.display_name,
                    "execution_kind": execution_kind,
                    "requested_version": source_dataset_version_id or target.current_version,
                },
                "runtime": {},
                "archived": {},
                "unknown": [],
                "target_name": target.display_name,
                "target_extra": target.extra,
                "execution_kind": execution_kind,
                "requested_version": source_dataset_version_id or target.current_version,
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
                if job.source_service == "knowledge":
                    await self._start_knowledge(job)
                elif job.source_service == "copilot":
                    await self._start_copilot(job)
                else:
                    raise AppError("不支持的评测对象", code=40060, status_code=400)
                await self.session.commit()
                await self.collect_job(job.id)
            except AppError as exc:
                job = await self.session.get(EvalJob, job_id) or job
                job.status = "FAILED"
                job.error_message = exc.message
                job.finished_at = datetime.now(UTC)
                job.lease_until = None
                await self.session.commit()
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
        if job.status == "SUCCESS":
            await self._apply_gate(job)
        await self.session.commit()
        await self.session.refresh(job)
        return job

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
        await AuditService(self.session).write(
            principal,
            action="EVAL_JOB_CANCELLED",
            target_type="eval_job",
            target_id=str(job.id),
            tenant_scope=[job.tenant_id],
        )
        await self.session.commit()
        await self.session.refresh(job)
        return job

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
        if cases:
            security_rows = [
                row
                for row in cases
                if row.attribution_code in {"PERMISSION_DENIED", "UNSAFE_EXECUTION"}
                or int((row.metrics or {}).get("unsafe_action_executions") or 0) > 0
            ]
            if security_rows:
                security_flag = all(row.status == "PASSED" for row in security_rows)
        apply_quality_gate(
            job,
            policy=policy,
            baseline=baseline,
            cases=cases,
            security_eval_passed=security_flag,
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
        row = await knowledge_client.post(
            f"/api/v1/internal/platform/evaluation/experiments/{job.source_experiment_id}/run",
            tenant_id=job.tenant_id,
            params={"actor_user_id": job.triggered_by},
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
        payload: dict[str, Any] = {
            "dataset_version_id": version_id,
            "mode": "SINGLE",
            "execution_kind": job.execution_kind or "REPLAY",
            "idempotency_key": job.idempotency_key,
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
                actual=redact({"answer": item.get("actual_answer")}),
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
