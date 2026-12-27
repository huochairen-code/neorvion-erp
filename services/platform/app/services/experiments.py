"""AI 实验编排。调度 V6 EvalJob，不重写 Agent / RAG / 评估器。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from app.core.exceptions import AppError
from app.models.evaluation import EvalCaseResult, EvalJob, EvalTarget
from app.models.experiment import Experiment, ExperimentRun, ExperimentVariant, PromptVersion
from app.schemas.auth import PlatformPrincipal
from app.services.audit import AuditService
from app.services.eval_governance import EvalGovernanceService
from app.services.evaluation import EvaluationHubService
from app.services.experiment_config import (
    COMBO_WARNING,
    DEFAULT_SAMPLES,
    MAX_LIVE_EXPERIMENTS,
    MAX_REPEATS,
    MAX_SAMPLES,
    MAX_VARIANTS,
    RAG_KEYS,
    combo_required,
    config_match,
    detect_kind,
    estimate_budget,
    experiment_catalog,
    over_budget,
    prompt_hash,
    reject_replay_for_kind,
    shared_freeze_fields,
    stable_hash,
    unsupported_rag_keys,
    validate_prompt_purpose,
    variant_snapshot,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

_EDITABLE = {"DRAFT"}
_ACTIVE_JOB = {"QUEUED", "RUNNING"}
_DONE_JOB = {"SUCCESS", "FAILED", "CANCELLED"}
_JOB_TO_RUN = {
    "QUEUED": "QUEUED",
    "RUNNING": "RUNNING",
    "SUCCESS": "SUCCESS",
    "FAILED": "FAILED",
    "CANCELLED": "CANCELLED",
}


class ExperimentService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def catalog(self) -> dict[str, Any]:
        return experiment_catalog()

    async def list_experiments(
        self, tenant_ids: list[int], page: int, page_size: int, status: str | None = None
    ) -> tuple[list[Experiment], int]:
        filters = [Experiment.tenant_id.in_(tenant_ids)]
        if status:
            filters.append(Experiment.status == status)
        total = int(
            await self.session.scalar(select(func.count()).select_from(Experiment).where(*filters)) or 0
        )
        rows = list(
            (
                await self.session.scalars(
                    select(Experiment)
                    .where(*filters)
                    .order_by(Experiment.id.desc())
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            ).all()
        )
        for row in rows:
            if row.status == "RUNNING":
                await self._sync_status(row)
        return rows, total

    async def get_experiment(self, experiment_id: int, tenant_ids: list[int]) -> Experiment:
        row = await self.session.get(Experiment, experiment_id)
        if row is None or row.tenant_id not in tenant_ids:
            raise AppError("实验不存在或不可访问", code=40480, status_code=404)
        if row.status == "RUNNING":
            await self._sync_status(row)
            await self.session.commit()
            await self.session.refresh(row)
        return row

    async def list_variants(self, experiment_id: int) -> list[ExperimentVariant]:
        return list(
            (
                await self.session.scalars(
                    select(ExperimentVariant)
                    .where(ExperimentVariant.experiment_id == experiment_id)
                    .order_by(ExperimentVariant.sort_order.asc(), ExperimentVariant.id.asc())
                )
            ).all()
        )

    async def list_runs(self, experiment_id: int) -> list[ExperimentRun]:
        return list(
            (
                await self.session.scalars(
                    select(ExperimentRun)
                    .where(ExperimentRun.experiment_id == experiment_id)
                    .order_by(ExperimentRun.id.asc())
                )
            ).all()
        )

    async def create_experiment(
        self,
        principal: PlatformPrincipal,
        tenant_ids: list[int],
        payload: dict[str, Any],
    ) -> Experiment:
        target = await self._require_target(int(payload["target_id"]), tenant_ids)
        source = target.source_service
        if source not in {"copilot", "knowledge"}:
            raise AppError("只支持 Copilot 或 Knowledge 实验", code=40080, status_code=400)
        variants = payload.get("variants") or []
        if not variants:
            raise AppError("至少需要一个 Baseline 方案", code=40081, status_code=400)
        baselines = [item for item in variants if str(item.get("role") or "").upper() == "BASELINE"]
        others = [item for item in variants if str(item.get("role") or "").upper() != "BASELINE"]
        if len(baselines) != 1:
            raise AppError("必须且只能设置一个 Baseline", code=40081, status_code=400)
        if not others:
            raise AppError("至少添加一个 Variant 对照方案", code=40081, status_code=400)
        if 1 + len(others) > MAX_VARIANTS:
            raise AppError(f"方案数量不能超过 {MAX_VARIANTS}", code=40081, status_code=400)
        execution_kind = str(payload.get("execution_kind") or "LIVE").upper()
        kind = detect_kind(baselines[0], others)
        forbidden = reject_replay_for_kind(kind, execution_kind)
        if forbidden:
            raise AppError(forbidden, code=40082, status_code=400)
        repeat_count = int(payload.get("repeat_count") or 1)
        if repeat_count < 1 or repeat_count > MAX_REPEATS:
            raise AppError(f"重复次数必须在 1～{MAX_REPEATS}", code=40083, status_code=400)
        max_samples = payload.get("max_samples")
        if max_samples is not None:
            max_samples = int(max_samples)
            if max_samples < 1 or max_samples > MAX_SAMPLES:
                raise AppError(f"样本上限必须在 1～{MAX_SAMPLES}", code=40083, status_code=400)
        for item in variants:
            rag_bad = unsupported_rag_keys(item.get("rag") or {})
            if rag_bad:
                raise AppError(
                    "暂不支持：" + "；".join(f"{key}（{reason}）" for key, reason in rag_bad.items()),
                    code=40084,
                    status_code=400,
                )
            purpose = ((item.get("prompt") or {}).get("prompt_purpose")) or None
            prompt_err = validate_prompt_purpose(purpose, source)
            if prompt_err:
                raise AppError(prompt_err, code=40084, status_code=400)
        key = payload.get("idempotency_key") or f"exp:{target.id}:{principal.user_id}:{uuid.uuid4().hex[:10]}"
        existing = await self.session.scalar(select(Experiment).where(Experiment.idempotency_key == key))
        if existing is not None:
            if existing.tenant_id != target.tenant_id:
                raise AppError("幂等键已被其他实验占用", code=40980, status_code=409)
            return existing
        combo = combo_required(kind)
        notes = [COMBO_WARNING] if combo else []
        row = Experiment(
            tenant_id=target.tenant_id,
            target_id=target.id,
            name=str(payload["name"]).strip(),
            purpose=str(payload.get("purpose") or "").strip(),
            hypothesis=str(payload.get("hypothesis") or "").strip(),
            source_service=source,
            experiment_kind=kind,
            execution_kind=execution_kind,
            coverage_scope=str(payload.get("coverage_scope") or "SOURCE").upper(),
            enable_judge=bool(payload.get("enable_judge")),
            source_dataset_id=target.source_dataset_id,
            source_dataset_version=payload.get("source_dataset_version") or target.current_version,
            repeat_count=repeat_count,
            max_samples=max_samples,
            token_budget=payload.get("token_budget"),
            cost_budget=payload.get("cost_budget"),
            status="DRAFT",
            combo_warning=combo,
            comparability_notes=notes,
            idempotency_key=key,
            created_by=principal.user_id,
            cloned_from_id=payload.get("cloned_from_id"),
            config_snapshot={"draft": True},
        )
        self.session.add(row)
        await self.session.flush()
        for index, item in enumerate(baselines + others):
            await self._add_variant(row, item, index)
        await AuditService(self.session).write(
            principal,
            action="EXPERIMENT_CREATED",
            target_type="experiment",
            target_id=str(row.id),
            tenant_scope=[row.tenant_id],
            detail={"kind": kind, "combo": combo},
        )
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def update_experiment(
        self,
        principal: PlatformPrincipal,
        experiment_id: int,
        tenant_ids: list[int],
        payload: dict[str, Any],
    ) -> Experiment:
        row = await self.get_experiment(experiment_id, tenant_ids)
        if row.status not in _EDITABLE:
            raise AppError("实验启动后配置已冻结，不能修改已经运行过的方案", code=40981, status_code=409)
        for field in ("name", "purpose", "hypothesis"):
            if field in payload and payload[field] is not None:
                setattr(row, field, str(payload[field]).strip())
        if payload.get("execution_kind"):
            row.execution_kind = str(payload["execution_kind"]).upper()
        if payload.get("coverage_scope"):
            row.coverage_scope = str(payload["coverage_scope"]).upper()
        if "enable_judge" in payload:
            row.enable_judge = bool(payload["enable_judge"])
        if "repeat_count" in payload and payload["repeat_count"] is not None:
            value = int(payload["repeat_count"])
            if value < 1 or value > MAX_REPEATS:
                raise AppError(f"重复次数必须在 1～{MAX_REPEATS}", code=40083, status_code=400)
            row.repeat_count = value
        if "max_samples" in payload:
            row.max_samples = int(payload["max_samples"]) if payload["max_samples"] is not None else None
        if "token_budget" in payload:
            row.token_budget = payload["token_budget"]
        if "cost_budget" in payload:
            row.cost_budget = payload["cost_budget"]
        if payload.get("source_dataset_version") is not None:
            row.source_dataset_version = int(payload["source_dataset_version"])
        if payload.get("variants") is not None:
            current = await self.list_variants(row.id)
            for item in current:
                await self.session.delete(item)
            await self.session.flush()
            variants = payload["variants"]
            baselines = [item for item in variants if str(item.get("role") or "").upper() == "BASELINE"]
            others = [item for item in variants if str(item.get("role") or "").upper() != "BASELINE"]
            if len(baselines) != 1 or not others:
                raise AppError("必须保留一个 Baseline 和至少一个 Variant", code=40081, status_code=400)
            row.experiment_kind = detect_kind(baselines[0], others)
            row.combo_warning = combo_required(row.experiment_kind)
            row.comparability_notes = [COMBO_WARNING] if row.combo_warning else []
            for index, item in enumerate(baselines + others):
                await self._add_variant(row, item, index)
        row.updated_at = datetime.now(UTC)
        await AuditService(self.session).write(
            principal,
            action="EXPERIMENT_UPDATED",
            target_type="experiment",
            target_id=str(row.id),
            tenant_scope=[row.tenant_id],
        )
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def start(
        self, principal: PlatformPrincipal, experiment_id: int, tenant_ids: list[int]
    ) -> Experiment:
        row = await self.get_experiment(experiment_id, tenant_ids)
        if row.status not in _EDITABLE and row.status != "RUNNING":
            raise AppError("只有未启动的实验可以开始执行", code=40982, status_code=409)
        variants = await self.list_variants(row.id)
        baselines = [item for item in variants if item.role == "BASELINE"]
        others = [item for item in variants if item.role == "VARIANT"]
        if len(baselines) != 1 or not others:
            raise AppError("实验方案不完整", code=40081, status_code=400)
        forbidden = reject_replay_for_kind(row.experiment_kind, row.execution_kind)
        if forbidden:
            raise AppError(forbidden, code=40082, status_code=400)
        if row.status == "DRAFT" and row.execution_kind in {"LIVE", "END_TO_END"}:
            active = int(
                await self.session.scalar(
                    select(func.count())
                    .select_from(Experiment)
                    .where(
                        Experiment.tenant_id == row.tenant_id,
                        Experiment.status == "RUNNING",
                        Experiment.execution_kind.in_(("LIVE", "END_TO_END")),
                        Experiment.id != row.id,
                    )
                )
                or 0
            )
            if active >= MAX_LIVE_EXPERIMENTS:
                raise AppError("LIVE 实验并发已达上限，请等待当前实验完成", code=42980, status_code=429)
        samples = row.max_samples or DEFAULT_SAMPLES
        estimated = estimate_budget(
            samples=samples,
            repeats=row.repeat_count,
            variants=len(variants),
        )
        budget_err = over_budget(
            estimated,
            token_budget=int(row.token_budget) if row.token_budget is not None else None,
            max_samples=row.max_samples,
            samples=samples,
        )
        if budget_err:
            raise AppError(budget_err, code=40085, status_code=400)
        if row.status == "DRAFT":
            now = datetime.now(UTC)
            shared = shared_freeze_fields(
                source_service=row.source_service,
                target_id=row.target_id,
                dataset_id=row.source_dataset_id,
                dataset_version=row.source_dataset_version,
                execution_kind=row.execution_kind,
                coverage_scope=row.coverage_scope,
                enable_judge=row.enable_judge,
                case_keys=[],
                repeat_count=row.repeat_count,
                max_samples=row.max_samples,
                token_budget=int(row.token_budget) if row.token_budget is not None else None,
                cost_budget=float(row.cost_budget) if row.cost_budget is not None else None,
            )
            shared["estimated"] = estimated
            shared["combo_warning"] = COMBO_WARNING if row.combo_warning else None
            row.config_snapshot = shared
            row.config_hash = stable_hash(shared)
            row.status = "RUNNING"
            row.frozen_at = now
            row.started_at = now
            row.updated_at = now
        hub = EvaluationHubService(self.session)
        job_ids: list[int] = []
        for variant in variants:
            snap = variant.config_snapshot or variant_snapshot(
                {"model": variant.model_config_json, "prompt": {}, "rag": variant.rag_config}
            )
            variant.config_snapshot = snap
            variant.config_hash = stable_hash(snap)
            for repeat in range(1, row.repeat_count + 1):
                run_key = f"exp:{row.id}:var:{variant.id}:r:{repeat}"
                existing_run = await self.session.scalar(
                    select(ExperimentRun).where(ExperimentRun.idempotency_key == run_key)
                )
                if existing_run is not None:
                    if existing_run.eval_job_id:
                        job_ids.append(existing_run.eval_job_id)
                    continue
                overrides = await self._overrides_for(variant)
                job = await hub.create_job(
                    principal,
                    target_id=row.target_id,
                    tenant_ids=tenant_ids,
                    execution_kind=row.execution_kind,
                    source_dataset_version_id=row.source_dataset_version,
                    idempotency_key=run_key,
                    coverage_scope=row.coverage_scope,
                    enable_judge=row.enable_judge,
                    token_budget=int(row.token_budget) if row.token_budget is not None else None,
                    cost_budget=float(row.cost_budget) if row.cost_budget is not None else None,
                    experiment_overrides=overrides,
                )
                run = ExperimentRun(
                    experiment_id=row.id,
                    variant_id=variant.id,
                    eval_job_id=job.id,
                    repeat_index=repeat,
                    status="QUEUED",
                    expected_config=overrides,
                    idempotency_key=run_key,
                )
                self.session.add(run)
                await self.session.commit()
                job_ids.append(job.id)
        await AuditService(self.session).write(
            principal,
            action="EXPERIMENT_STARTED",
            target_type="experiment",
            target_id=str(row.id),
            tenant_scope=[row.tenant_id],
            detail={"jobs": job_ids, "kind": row.experiment_kind, "combo": row.combo_warning},
        )
        await self.session.commit()
        await self.session.refresh(row)
        from app.tasks import worker

        for job_id in job_ids:
            await worker.schedule_eval(job_id)
        return row

    async def cancel(
        self, principal: PlatformPrincipal, experiment_id: int, tenant_ids: list[int]
    ) -> Experiment:
        row = await self.get_experiment(experiment_id, tenant_ids)
        if row.status in {"SUCCESS", "FAILED", "CANCELLED"}:
            return row
        hub = EvaluationHubService(self.session)
        runs = await self.list_runs(row.id)
        for run in runs:
            if run.eval_job_id and run.status in _ACTIVE_JOB:
                try:
                    await hub.cancel_job(principal, run.eval_job_id, tenant_ids)
                except AppError:
                    run.error_message = "源评测任务取消未确认"
                run.status = "CANCELLED"
        row.status = "CANCELLED"
        row.cancelled_by = principal.user_id
        row.finished_at = datetime.now(UTC)
        row.error_message = "管理员取消"
        row.updated_at = datetime.now(UTC)
        await AuditService(self.session).write(
            principal,
            action="EXPERIMENT_CANCELLED",
            target_type="experiment",
            target_id=str(row.id),
            tenant_scope=[row.tenant_id],
        )
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def clone(
        self, principal: PlatformPrincipal, experiment_id: int, tenant_ids: list[int]
    ) -> Experiment:
        source = await self.get_experiment(experiment_id, tenant_ids)
        variants = await self.list_variants(source.id)
        payload = {
            "target_id": source.target_id,
            "name": f"{source.name}（复现）",
            "purpose": source.purpose,
            "hypothesis": source.hypothesis,
            "execution_kind": source.execution_kind,
            "coverage_scope": source.coverage_scope,
            "enable_judge": source.enable_judge,
            "source_dataset_version": source.source_dataset_version,
            "repeat_count": source.repeat_count,
            "max_samples": source.max_samples,
            "token_budget": int(source.token_budget) if source.token_budget is not None else None,
            "cost_budget": float(source.cost_budget) if source.cost_budget is not None else None,
            "cloned_from_id": source.id,
            "variants": [
                {
                    "role": item.role,
                    "name": item.name,
                    "model": item.model_config_json,
                    "rag": item.rag_config,
                    "prompt": (item.config_snapshot or {}).get("prompt") or {},
                }
                for item in variants
            ],
        }
        return await self.create_experiment(principal, tenant_ids, payload)

    async def compare(
        self, principal: PlatformPrincipal, experiment_id: int, tenant_ids: list[int]
    ) -> dict[str, Any]:
        row = await self.get_experiment(experiment_id, tenant_ids)
        variants = await self.list_variants(row.id)
        runs = await self.list_runs(row.id)
        baseline = next((item for item in variants if item.role == "BASELINE"), None)
        if baseline is None:
            raise AppError("缺少 Baseline", code=40081, status_code=400)
        baseline_run = self._latest_success(runs, baseline.id) or self._latest(runs, baseline.id)
        if baseline_run is None or baseline_run.eval_job_id is None:
            raise AppError("Baseline 尚无评测任务", code=40086, status_code=400)
        gov = EvalGovernanceService(self.session)
        comparisons = []
        for variant in variants:
            if variant.role == "BASELINE":
                continue
            candidate = self._latest_success(runs, variant.id) or self._latest(runs, variant.id)
            if candidate is None or candidate.eval_job_id is None:
                comparisons.append(
                    {
                        "variant_id": variant.id,
                        "variant_name": variant.name,
                        "status": "MISSING",
                        "note": "该方案尚无结果，不影响其他方案已完成对比",
                    }
                )
                continue
            cmp_row = await gov.compare(
                principal,
                tenant_ids,
                baseline_job_id=baseline_run.eval_job_id,
                candidate_job_id=candidate.eval_job_id,
            )
            comparisons.append(
                {
                    "variant_id": variant.id,
                    "variant_name": variant.name,
                    "comparison_id": cmp_row.id,
                    "baseline_job_id": baseline_run.eval_job_id,
                    "candidate_job_id": candidate.eval_job_id,
                    "comparable": cmp_row.comparable,
                    "incompatibility_reason": cmp_row.incompatibility_reason,
                    "summary": cmp_row.summary,
                    "case_diff": cmp_row.case_diff,
                    "config_match": {
                        "baseline": baseline_run.config_match,
                        "variant": candidate.config_match,
                        "baseline_reason": baseline_run.mismatch_reason,
                        "variant_reason": candidate.mismatch_reason,
                    },
                    "combo_warning": COMBO_WARNING if row.combo_warning else None,
                    "publish_note": "实验结果更好也不能自动发布到生产或替换线上 Prompt / 模型。",
                }
            )
        return {
            "experiment_id": row.id,
            "experiment_kind": row.experiment_kind,
            "combo_warning": COMBO_WARNING if row.combo_warning else None,
            "comparability_notes": row.comparability_notes,
            "baseline_variant_id": baseline.id,
            "items": comparisons,
        }

    async def case_diff(
        self, experiment_id: int, tenant_ids: list[int], case_key: str
    ) -> dict[str, Any]:
        row = await self.get_experiment(experiment_id, tenant_ids)
        variants = await self.list_variants(row.id)
        runs = await self.list_runs(row.id)
        sides = []
        for variant in variants:
            run = self._latest_success(runs, variant.id) or self._latest(runs, variant.id)
            if run is None or run.eval_job_id is None:
                sides.append({"variant_id": variant.id, "variant_name": variant.name, "missing": True})
                continue
            case = await self.session.scalar(
                select(EvalCaseResult).where(
                    EvalCaseResult.job_id == run.eval_job_id,
                    EvalCaseResult.source_case_id == case_key,
                )
            )
            job = await self.session.get(EvalJob, run.eval_job_id)
            sides.append(
                {
                    "variant_id": variant.id,
                    "variant_name": variant.name,
                    "role": variant.role,
                    "job_id": run.eval_job_id,
                    "status": None if case is None else case.status,
                    "missing": case is None,
                    "expected": None if case is None else case.expected,
                    "actual": None if case is None else case.actual,
                    "metrics": None if case is None else case.metrics,
                    "failure_reason": None if case is None else case.failure_reason,
                    "hard_failed": False if case is None else case.hard_failed,
                    "trace_id": None if case is None else case.trace_id,
                    "evaluator_versions": (job.evaluator_versions if job else {}),
                    "expected_config": run.expected_config,
                    "actual_config": run.actual_config,
                    "config_match": run.config_match,
                }
            )
        coverage = [item for item in sides if not item.get("missing")]
        return {
            "experiment_id": row.id,
            "case_key": case_key,
            "coverage": f"{len(coverage)}/{len(sides)}",
            "hard_fail_note": "安全硬失败不允许被其他高分抵消。",
            "sides": sides,
        }

    async def list_prompt_versions(
        self, tenant_ids: list[int], purpose: str | None = None
    ) -> list[PromptVersion]:
        stmt = select(PromptVersion).where(PromptVersion.tenant_id.in_(tenant_ids)).order_by(PromptVersion.id.desc())
        if purpose:
            stmt = stmt.where(PromptVersion.purpose == purpose)
        return list((await self.session.scalars(stmt)).all())

    async def create_prompt_version(
        self, principal: PlatformPrincipal, tenant_ids: list[int], payload: dict[str, Any]
    ) -> PromptVersion:
        if not tenant_ids:
            raise AppError("缺少租户范围", code=40030, status_code=400)
        tenant_id = int(payload.get("tenant_id") or tenant_ids[0])
        if tenant_id not in tenant_ids:
            raise AppError("租户不可访问", code=40480, status_code=404)
        purpose = str(payload["purpose"]).upper()
        content = str(payload["content"])
        variables = list(payload.get("variables") or [])
        row = PromptVersion(
            tenant_id=tenant_id,
            purpose=purpose,
            name=str(payload["name"]).strip(),
            version=str(payload["version"]).strip(),
            content=content,
            variables=variables,
            content_hash=prompt_hash(content, purpose=purpose, variables=variables),
            created_by=principal.user_id,
        )
        self.session.add(row)
        await AuditService(self.session).write(
            principal,
            action="PROMPT_VERSION_CREATED",
            target_type="prompt_version",
            target_id="pending",
            tenant_scope=[tenant_id],
            detail={"purpose": purpose, "name": row.name, "version": row.version},
        )
        try:
            await self.session.commit()
        except Exception as exc:
            await self.session.rollback()
            raise AppError("同名同版本 Prompt 已存在", code=40983, status_code=409) from exc
        await self.session.refresh(row)
        return row

    async def prompt_diff(self, left_id: int, right_id: int, tenant_ids: list[int]) -> dict[str, Any]:
        left = await self.session.get(PromptVersion, left_id)
        right = await self.session.get(PromptVersion, right_id)
        if left is None or right is None or left.tenant_id not in tenant_ids or right.tenant_id not in tenant_ids:
            raise AppError("Prompt 版本不存在或不可访问", code=40481, status_code=404)
        return {
            "left": _prompt_out(left),
            "right": _prompt_out(right),
            "same_hash": left.content_hash == right.content_hash,
            "content_changed": left.content != right.content,
            "purpose_changed": left.purpose != right.purpose,
        }

    async def sync_job(self, job_id: int) -> None:
        run = await self.session.scalar(select(ExperimentRun).where(ExperimentRun.eval_job_id == job_id))
        if run is None:
            return
        job = await self.session.get(EvalJob, job_id)
        if job is None:
            return
        run.status = _JOB_TO_RUN.get(job.status, run.status)
        run.error_message = job.error_message
        run.started_at = job.started_at
        run.finished_at = job.finished_at
        actual = _actual_from_job(job)
        run.actual_config = actual
        keys = list((run.expected_config or {}).keys())
        match_keys = [key for key in ("model", "model_name", "prompt_hash", "strategy", "top_k", "rerank") if key in keys or True]
        expected_flat = _flatten_expected(run.expected_config or {})
        actual_flat = _flatten_expected(actual)
        ok, reason = config_match(expected_flat, actual_flat, keys=match_keys)
        if job.status in {"SUCCESS", "FAILED"}:
            run.config_match = ok
            run.mismatch_reason = None if ok else reason
            if not ok and reason:
                experiment = await self.session.get(Experiment, run.experiment_id)
                if experiment is not None:
                    notes = list(experiment.comparability_notes or [])
                    text = f"方案 {run.variant_id} 实际配置与预期不一致：{reason}。结果可比性受限。"
                    if text not in notes:
                        notes.append(text)
                    experiment.comparability_notes = notes
        experiment = await self.session.get(Experiment, run.experiment_id)
        if experiment is not None:
            await self._sync_status(experiment)

    async def _sync_status(self, row: Experiment) -> None:
        runs = await self.list_runs(row.id)
        if not runs:
            return
        for run in runs:
            if run.eval_job_id:
                job = await self.session.get(EvalJob, run.eval_job_id)
                if job is not None:
                    run.status = _JOB_TO_RUN.get(job.status, run.status)
                    run.error_message = job.error_message
                    run.started_at = job.started_at
                    run.finished_at = job.finished_at
                    if job.status in _DONE_JOB:
                        actual = _actual_from_job(job)
                        run.actual_config = actual
                        expected_flat = _flatten_expected(run.expected_config or {})
                        actual_flat = _flatten_expected(actual)
                        ok, reason = config_match(
                            expected_flat,
                            actual_flat,
                            keys=["model", "model_name", "prompt_hash", "strategy", "top_k", "rerank"],
                        )
                        run.config_match = ok
                        run.mismatch_reason = None if ok else reason
        statuses = {item.status for item in runs}
        if statuses <= {"SUCCESS"}:
            row.status = "SUCCESS"
            row.finished_at = row.finished_at or datetime.now(UTC)
        elif statuses <= {"CANCELLED"}:
            row.status = "CANCELLED"
            row.finished_at = row.finished_at or datetime.now(UTC)
        elif statuses <= {"FAILED", "CANCELLED"}:
            row.status = "FAILED"
            row.finished_at = row.finished_at or datetime.now(UTC)
        elif "QUEUED" in statuses or "RUNNING" in statuses:
            row.status = "RUNNING"
        elif "SUCCESS" in statuses:
            row.status = "PARTIAL"
            row.finished_at = row.finished_at or datetime.now(UTC)
        else:
            row.status = "FAILED"
            row.finished_at = row.finished_at or datetime.now(UTC)
        row.updated_at = datetime.now(UTC)

    async def _add_variant(self, experiment: Experiment, item: dict[str, Any], index: int) -> ExperimentVariant:
        role = str(item.get("role") or "VARIANT").upper()
        if role not in {"BASELINE", "VARIANT"}:
            raise AppError("方案角色无效", code=40081, status_code=400)
        prompt_meta = dict(item.get("prompt") or {})
        prompt_id = prompt_meta.get("prompt_version_id")
        if prompt_id:
            prompt = await self.session.get(PromptVersion, int(prompt_id))
            if prompt is None or prompt.tenant_id != experiment.tenant_id:
                raise AppError("Prompt 版本不存在或不可访问", code=40481, status_code=404)
            prompt_meta["prompt_hash"] = prompt.content_hash
            prompt_meta["prompt_purpose"] = prompt.purpose
            prompt_meta["prompt_content"] = prompt.content
            prompt_meta["name"] = prompt.name
            prompt_meta["version"] = prompt.version
        elif prompt_meta.get("prompt_content"):
            prompt_meta["prompt_hash"] = prompt_hash(
                str(prompt_meta["prompt_content"]),
                purpose=str(prompt_meta.get("prompt_purpose") or "AGENT_ANSWER"),
                variables=list(prompt_meta.get("variables") or []),
            )
        snap = variant_snapshot({"model": item.get("model") or {}, "prompt": prompt_meta, "rag": item.get("rag") or {}})
        if prompt_meta.get("prompt_content"):
            snap.setdefault("prompt", {})["prompt_content"] = prompt_meta["prompt_content"]
            snap["prompt"]["prompt_hash"] = prompt_meta.get("prompt_hash")
            snap["prompt"]["prompt_purpose"] = prompt_meta.get("prompt_purpose")
        row = ExperimentVariant(
            experiment_id=experiment.id,
            role=role,
            name=str(item.get("name") or role).strip(),
            sort_order=index,
            model_config_json=dict(item.get("model") or {}),
            prompt_version_id=int(prompt_id) if prompt_id else None,
            rag_config=dict(item.get("rag") or {}),
            config_snapshot=snap,
            config_hash=stable_hash(snap),
            variable_keys=list(variant_snapshot({"model": item.get("model") or {}, "prompt": prompt_meta, "rag": item.get("rag") or {}}).keys()),
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def _overrides_for(self, variant: ExperimentVariant) -> dict[str, Any]:
        snap = variant.config_snapshot or {}
        prompt = dict(snap.get("prompt") or {})
        if variant.prompt_version_id and not prompt.get("prompt_content"):
            stored = await self.session.get(PromptVersion, variant.prompt_version_id)
            if stored is not None:
                prompt["prompt_content"] = stored.content
                prompt["prompt_hash"] = stored.content_hash
                prompt["prompt_purpose"] = stored.purpose
                prompt["prompt_version"] = stored.version
        return {
            "model": dict(variant.model_config_json or snap.get("model") or {}),
            "prompt": prompt,
            "rag": dict(variant.rag_config or snap.get("rag") or {}),
            "variant_id": variant.id,
            "variant_role": variant.role,
            "variant_name": variant.name,
            "experiment_id": variant.experiment_id,
        }

    async def _require_target(self, target_id: int, tenant_ids: list[int]) -> EvalTarget:
        target = await self.session.get(EvalTarget, target_id)
        if target is None or target.tenant_id not in tenant_ids:
            raise AppError("评测对象不存在或不可访问", code=40461, status_code=404)
        return target

    def _latest_success(self, runs: list[ExperimentRun], variant_id: int) -> ExperimentRun | None:
        matched = [item for item in runs if item.variant_id == variant_id and item.status == "SUCCESS"]
        return matched[-1] if matched else None

    def _latest(self, runs: list[ExperimentRun], variant_id: int) -> ExperimentRun | None:
        matched = [item for item in runs if item.variant_id == variant_id]
        return matched[-1] if matched else None


def experiment_out(row: Experiment, *, variants: list[ExperimentVariant] | None = None, runs: list[ExperimentRun] | None = None) -> dict[str, Any]:
    payload = {
        "id": row.id,
        "tenant_id": row.tenant_id,
        "target_id": row.target_id,
        "name": row.name,
        "purpose": row.purpose,
        "hypothesis": row.hypothesis,
        "source_service": row.source_service,
        "experiment_kind": row.experiment_kind,
        "execution_kind": row.execution_kind,
        "coverage_scope": row.coverage_scope,
        "enable_judge": row.enable_judge,
        "source_dataset_id": row.source_dataset_id,
        "source_dataset_version": row.source_dataset_version,
        "repeat_count": row.repeat_count,
        "max_samples": row.max_samples,
        "token_budget": int(row.token_budget) if row.token_budget is not None else None,
        "cost_budget": float(row.cost_budget) if row.cost_budget is not None else None,
        "status": row.status,
        "combo_warning": row.combo_warning,
        "combo_warning_text": COMBO_WARNING if row.combo_warning else None,
        "config_snapshot": row.config_snapshot,
        "config_hash": row.config_hash,
        "comparability_notes": row.comparability_notes,
        "error_message": row.error_message,
        "cloned_from_id": row.cloned_from_id,
        "started_at": row.started_at,
        "finished_at": row.finished_at,
        "frozen_at": row.frozen_at,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "progress": _progress(runs or []),
    }
    if variants is not None:
        payload["variants"] = [variant_out(item) for item in variants]
    if runs is not None:
        payload["runs"] = [run_out(item) for item in runs]
    return payload


def variant_out(row: ExperimentVariant) -> dict[str, Any]:
    return {
        "id": row.id,
        "experiment_id": row.experiment_id,
        "role": row.role,
        "name": row.name,
        "sort_order": row.sort_order,
        "model": row.model_config_json,
        "prompt_version_id": row.prompt_version_id,
        "rag": row.rag_config,
        "config_snapshot": row.config_snapshot,
        "config_hash": row.config_hash,
        "variable_keys": row.variable_keys,
    }


def run_out(row: ExperimentRun) -> dict[str, Any]:
    return {
        "id": row.id,
        "experiment_id": row.experiment_id,
        "variant_id": row.variant_id,
        "eval_job_id": row.eval_job_id,
        "repeat_index": row.repeat_index,
        "status": row.status,
        "expected_config": row.expected_config,
        "actual_config": row.actual_config,
        "config_match": row.config_match,
        "mismatch_reason": row.mismatch_reason,
        "error_message": row.error_message,
        "started_at": row.started_at,
        "finished_at": row.finished_at,
    }


def _prompt_out(row: PromptVersion) -> dict[str, Any]:
    return {
        "id": row.id,
        "tenant_id": row.tenant_id,
        "purpose": row.purpose,
        "name": row.name,
        "version": row.version,
        "content": row.content,
        "variables": row.variables,
        "content_hash": row.content_hash,
        "created_at": row.created_at,
    }


def _progress(runs: list[ExperimentRun]) -> dict[str, Any]:
    total = len(runs)
    done = len([item for item in runs if item.status in {"SUCCESS", "FAILED", "CANCELLED", "PARTIAL"}])
    success = len([item for item in runs if item.status == "SUCCESS"])
    failed = len([item for item in runs if item.status == "FAILED"])
    return {
        "total": total,
        "done": done,
        "success": success,
        "failed": failed,
        "percent": int(done * 100 / total) if total else 0,
    }


def _actual_from_job(job: EvalJob) -> dict[str, Any]:
    snapshot = job.config_snapshot if isinstance(job.config_snapshot, dict) else {}
    runtime = snapshot.get("runtime") if isinstance(snapshot.get("runtime"), dict) else {}
    archived = snapshot.get("archived") if isinstance(snapshot.get("archived"), dict) else {}
    source_cfg = (
        archived.get("config_snapshot")
        or runtime.get("config_snapshot")
        or snapshot.get("config_snapshot")
        or {}
    )
    if not isinstance(source_cfg, dict):
        source_cfg = {}
    return {
        "source_run_id": job.source_run_id,
        "execution_kind": job.execution_kind,
        "coverage_scope": job.coverage_scope,
        "dataset_version": job.source_dataset_version,
        "dataset_content_hash": job.dataset_content_hash,
        "model_name": source_cfg.get("model_name") or source_cfg.get("chat_model"),
        "model_provider": source_cfg.get("model_provider"),
        "prompt_version": source_cfg.get("prompt_version"),
        "prompt_hash": source_cfg.get("prompt_hash"),
        "strategy": source_cfg.get("strategy"),
        "top_k": source_cfg.get("top_k"),
        "rerank": source_cfg.get("rerank"),
        "actual_model_calls": (snapshot.get("actual_model") or source_cfg.get("actual_model")),
        "source_config": source_cfg,
    }


def _flatten_expected(payload: dict[str, Any]) -> dict[str, Any]:
    model = payload.get("model") if isinstance(payload.get("model"), dict) else {}
    prompt = payload.get("prompt") if isinstance(payload.get("prompt"), dict) else {}
    rag = payload.get("rag") if isinstance(payload.get("rag"), dict) else {}
    return {
        "model": model.get("model"),
        "model_name": model.get("model") or payload.get("model_name"),
        "provider": model.get("provider"),
        "prompt_hash": prompt.get("prompt_hash") or payload.get("prompt_hash"),
        "strategy": rag.get("strategy") or payload.get("strategy"),
        "top_k": rag.get("top_k") if rag.get("top_k") is not None else payload.get("top_k"),
        "rerank": rag.get("rerank") if rag.get("rerank") is not None else payload.get("rerank"),
        **{key: rag.get(key) for key in RAG_KEYS if key in rag},
    }
