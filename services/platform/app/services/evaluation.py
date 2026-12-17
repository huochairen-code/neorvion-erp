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
from app.core.redaction import redact
from app.models.evaluation import EvalCaseResult, EvalJob, EvalTarget
from app.schemas.auth import PlatformPrincipal
from app.services.audit import AuditService
from app.tasks.locks import acquire_lock, lock_key, release_lock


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

    async def list_case_results(self, job_id: int, tenant_ids: list[int]) -> list[EvalCaseResult]:
        await self.get_job(job_id, tenant_ids)
        return list(
            (
                await self.session.scalars(
                    select(EvalCaseResult)
                    .where(EvalCaseResult.job_id == job_id)
                    .order_by(EvalCaseResult.id.asc())
                )
            ).all()
        )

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
        key = idempotency_key or f"eval:{target_id}:{principal.user_id}:{uuid.uuid4().hex[:10]}"
        existing = await self.session.scalar(select(EvalJob).where(EvalJob.idempotency_key == key))
        if existing is not None:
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
        token = uuid.uuid4().hex
        if not await acquire_lock(lock_key("eval", job_id), token):
            raise AppError("评测任务正在执行", code=40960, status_code=409)
        try:
            job = await self.session.get(EvalJob, job_id)
            if job is None:
                raise AppError("评测任务不存在", code=40460, status_code=404)
            if job.status not in {"QUEUED", "RUNNING"}:
                return job
            job.status = "RUNNING"
            job.started_at = datetime.now(UTC)
            await self.session.commit()
            try:
                if job.source_service == "knowledge":
                    await self._start_knowledge(job)
                elif job.source_service == "copilot":
                    await self._start_copilot(job)
                else:
                    raise AppError("不支持的评测对象", code=40060, status_code=400)
                await self.collect_job(job.id)
            except AppError as exc:
                job.status = "FAILED"
                job.error_message = exc.message
                job.finished_at = datetime.now(UTC)
                await self.session.commit()
            return job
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
        await self.session.commit()
        await self.session.refresh(job)
        return job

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
        version_id = int((picked or versions[-1])["id"])
        job.source_dataset_version = version_id
        row = await copilot_client.post(
            "/api/v1/internal/platform/evaluation/runs",
            tenant_id=job.tenant_id,
            params={"actor_user_id": job.triggered_by},
            json={
                "dataset_version_id": version_id,
                "mode": "SINGLE",
                "execution_kind": job.execution_kind or "REPLAY",
                "idempotency_key": job.idempotency_key,
            },
        )
        job.source_run_id = int(row["id"])
        await self.session.flush()

    async def _collect_knowledge(self, job: EvalJob) -> None:
        row = await knowledge_client.get(
            f"/api/v1/internal/platform/evaluation/runs/{job.source_run_id}",
            tenant_id=job.tenant_id,
        )
        status = str(row.get("status") or "").upper()
        job.summary_metrics = redact(row.get("metrics") or {})
        if status in {"SUCCEEDED", "SUCCESS", "COMPLETED"}:
            job.status = "SUCCESS"
            job.finished_at = datetime.now(UTC)
        elif status in {"FAILED", "CANCELLED", "CANCELED"}:
            job.status = "FAILED" if status == "FAILED" else "CANCELLED"
            job.error_message = row.get("error_message")
            job.finished_at = datetime.now(UTC)
        else:
            job.status = "RUNNING"
        results = await knowledge_client.get(
            f"/api/v1/internal/platform/evaluation/runs/{job.source_run_id}/results",
            tenant_id=job.tenant_id,
        )
        for item in results or []:
            failed = bool(item.get("error_message")) or str(item.get("result_status")) != "SUCCESS"
            stmt = insert(EvalCaseResult).values(
                job_id=job.id,
                source_case_id=str(item.get("case_id")),
                status="FAILED" if failed else "PASSED",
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
                    }
                ),
                failure_reason=item.get("error_message") or item.get("judge_error"),
                judge_type="DETERMINISTIC",
            )
            stmt = stmt.on_conflict_do_update(
                constraint="uq_platform_eval_case",
                set_={
                    "status": stmt.excluded.status,
                    "expected": stmt.excluded.expected,
                    "actual": stmt.excluded.actual,
                    "metrics": stmt.excluded.metrics,
                    "failure_reason": stmt.excluded.failure_reason,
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
        if status in {"SUCCEEDED", "SUCCESS", "COMPLETED"}:
            job.status = "SUCCESS"
            job.finished_at = datetime.now(UTC)
        elif status in {"FAILED", "CANCELLED"}:
            job.status = status
            job.finished_at = datetime.now(UTC)
        else:
            job.status = "RUNNING"
        for item in detail.get("cases") or []:
            outcome = str(item.get("task_outcome") or item.get("status") or "").upper()
            failed = outcome in {"FAILED", "ERROR"} or str(item.get("status")).upper() == "FAILED"
            stmt = insert(EvalCaseResult).values(
                job_id=job.id,
                source_case_id=str(item.get("case_key") or item.get("id")),
                status="FAILED" if failed else "PASSED",
                expected=redact({"assertions": item.get("assertion_results")}),
                actual=redact({"answer": item.get("actual_answer")}),
                metrics=redact(item.get("metrics") or {}),
                failure_reason=_copilot_failure_reason(item),
                judge_type=_judge_type(item),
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
                },
            )
            await self.session.execute(stmt)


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
