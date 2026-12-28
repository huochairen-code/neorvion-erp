"""持续评测计划：创建、暂停、触发、预算与并发控制。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.models.evaluation import EvalJob, EvalPlan, EvalTarget
from app.schemas.auth import PlatformPrincipal
from app.services.audit import AuditService
from app.services.fix_lifecycle import verification_class_for
from app.services.schedule import (
    VERSION_TRIGGERS,
    advance_next_run,
    concurrency_blocked,
    estimated_usage,
    frequency_blocked,
    reject_live_kind,
    trigger_key_for,
)

_ACTIVE_JOBS = {"QUEUED", "RUNNING"}


class EvalPlanService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_plans(self, tenant_ids: list[int]) -> list[EvalPlan]:
        return list(
            (
                await self.session.scalars(
                    select(EvalPlan)
                    .where(EvalPlan.tenant_id.in_(tenant_ids))
                    .order_by(EvalPlan.id.desc())
                )
            ).all()
        )

    async def get_plan(self, plan_id: int, tenant_ids: list[int]) -> EvalPlan:
        plan = await self.session.get(EvalPlan, plan_id)
        if plan is None or plan.tenant_id not in tenant_ids:
            raise AppError("评测计划不存在或不可访问", code=40480, status_code=404)
        return plan

    async def create_plan(
        self,
        principal: PlatformPrincipal,
        tenant_ids: list[int],
        payload: dict[str, Any],
    ) -> EvalPlan:
        target = await self.session.get(EvalTarget, int(payload["target_id"]))
        if target is None or target.tenant_id not in tenant_ids:
            raise AppError("评测对象不存在或不可访问", code=40461, status_code=404)
        trigger_kind = str(payload.get("trigger_kind") or "MANUAL").upper()
        if trigger_kind not in {"MANUAL", "INTERVAL", "VERSION_CHANGE", "CANDIDATE", *VERSION_TRIGGERS}:
            raise AppError("不支持的触发方式", code=40081, status_code=400)
        allow_live = bool(payload.get("allow_live_candidate") or payload.get("trusted_live"))
        kind = str(payload.get("execution_kind") or "REPLAY").upper()
        if trigger_kind == "INTERVAL":
            kind = "REPLAY"
            allow_live = False
        live_error = reject_live_kind(
            kind, allow_trusted_live=allow_live, trigger_kind=trigger_kind
        )
        if live_error:
            raise AppError(live_error, code=40080, status_code=400)
        now = datetime.now(UTC)
        interval = max(int(payload.get("interval_minutes") or 1440), 5)
        plan = EvalPlan(
            name=str(payload["name"]).strip(),
            target_id=target.id,
            tenant_id=target.tenant_id,
            source_service=target.source_service,
            dataset_version_id=payload.get("dataset_version_id") or target.current_version,
            execution_kind=kind if allow_live and kind == "LIVE" else "REPLAY",
            eval_config=payload.get("eval_config") or {},
            scoring=payload.get("scoring") or {},
            baseline_job_id=payload.get("baseline_job_id"),
            gate_policy=payload.get("gate_policy") or {},
            trigger_kind=trigger_kind,
            interval_minutes=interval,
            timeout_seconds=int(payload.get("timeout_seconds") or 1800),
            max_retries=int(payload.get("max_retries") or 2),
            max_concurrency=max(int(payload.get("max_concurrency") or 1), 1),
            max_samples=payload.get("max_samples"),
            token_budget=payload.get("token_budget"),
            cost_budget=payload.get("cost_budget"),
            min_interval_seconds=int(payload.get("min_interval_seconds") or 300),
            enabled=bool(payload.get("enabled", True)),
            paused=False,
            next_run_at=now + timedelta(minutes=interval) if trigger_kind == "INTERVAL" else None,
            created_by=principal.user_id,
            allow_live_candidate=allow_live,
            trusted_live=allow_live,
            verification_class=verification_class_for(
                execution_kind=kind if allow_live else "REPLAY", replay_of_job_id=None
            ),
        )
        self.session.add(plan)
        await AuditService(self.session).write(
            principal,
            action="EVAL_PLAN_CREATED",
            target_type="eval_plan",
            target_id="pending",
            tenant_scope=[target.tenant_id],
            detail={"trigger_kind": trigger_kind, "name": plan.name},
        )
        await self.session.commit()
        await self.session.refresh(plan)
        return plan

    async def patch_plan(
        self,
        principal: PlatformPrincipal,
        tenant_ids: list[int],
        plan_id: int,
        payload: dict[str, Any],
    ) -> EvalPlan:
        plan = await self.get_plan(plan_id, tenant_ids)
        allowed = {
            "name",
            "dataset_version_id",
            "eval_config",
            "scoring",
            "baseline_job_id",
            "gate_policy",
            "interval_minutes",
            "timeout_seconds",
            "max_retries",
            "max_concurrency",
            "max_samples",
            "token_budget",
            "cost_budget",
            "min_interval_seconds",
            "enabled",
            "allow_live_candidate",
            "trusted_live",
        }
        for key, value in payload.items():
            if key in allowed and value is not None:
                setattr(plan, key, value)
        if payload.get("paused") is False and plan.paused:
            plan.paused = False
            if plan.trigger_kind == "INTERVAL":
                plan.next_run_at = datetime.now(UTC) + timedelta(minutes=plan.interval_minutes)
        elif payload.get("paused") is True:
            plan.paused = True
        if "enabled" in payload:
            plan.enabled = bool(payload["enabled"])
        plan.updated_at = datetime.now(UTC)
        await AuditService(self.session).write(
            principal,
            action="EVAL_PLAN_UPDATED",
            target_type="eval_plan",
            target_id=str(plan.id),
            tenant_scope=[plan.tenant_id],
            detail=payload,
        )
        await self.session.commit()
        await self.session.refresh(plan)
        return plan

    async def pause(self, principal: PlatformPrincipal, tenant_ids: list[int], plan_id: int) -> EvalPlan:
        return await self.patch_plan(principal, tenant_ids, plan_id, {"paused": True})

    async def resume(self, principal: PlatformPrincipal, tenant_ids: list[int], plan_id: int) -> EvalPlan:
        return await self.patch_plan(principal, tenant_ids, plan_id, {"paused": False})

    async def due_plans(self, now: datetime | None = None) -> list[EvalPlan]:
        current = now or datetime.now(UTC)
        return list(
            (
                await self.session.scalars(
                    select(EvalPlan).where(
                        EvalPlan.enabled.is_(True),
                        EvalPlan.paused.is_(False),
                        EvalPlan.trigger_kind == "INTERVAL",
                        EvalPlan.next_run_at.is_not(None),
                        EvalPlan.next_run_at <= current,
                    )
                )
            ).all()
        )

    async def running_count(self, plan_id: int) -> int:
        return int(
            await self.session.scalar(
                select(func.count())
                .select_from(EvalJob)
                .where(EvalJob.plan_id == plan_id, EvalJob.status.in_(_ACTIVE_JOBS))
            )
            or 0
        )

    async def trigger(
        self,
        principal: PlatformPrincipal,
        tenant_ids: list[int],
        plan_id: int,
        *,
        trigger_kind: str,
        event_key: str | None = None,
        slot: datetime | None = None,
        skip_frequency: bool = False,
    ) -> EvalJob | None:
        """创建一次评测任务。唯一 (plan_id, trigger_key) 防止同一窗口重复执行。"""
        plan = await self.get_plan(plan_id, tenant_ids)
        return await self._enqueue(principal, plan, trigger_kind, event_key=event_key, slot=slot, skip_frequency=skip_frequency)

    async def _enqueue(
        self,
        principal: PlatformPrincipal,
        plan: EvalPlan,
        trigger_kind: str,
        *,
        event_key: str | None = None,
        slot: datetime | None = None,
        skip_frequency: bool = False,
    ) -> EvalJob | None:
        now = datetime.now(UTC)
        if not plan.enabled or plan.paused:
            raise AppError("计划已暂停或停用", code=40980, status_code=409)
        if trigger_kind in VERSION_TRIGGERS and not event_key:
            raise AppError("版本或配置变更触发必须提供显式 event_key，不伪造自动检测", code=40089, status_code=400)
        if frequency_blocked(plan.last_triggered_at, now, plan.min_interval_seconds) and not skip_frequency:
            raise AppError("超过最大执行频率", code=42980, status_code=429)
        running = await self.running_count(plan.id)
        if concurrency_blocked(running, plan.max_concurrency):
            raise AppError("计划并发已满", code=42981, status_code=429)
        live_error = reject_live_kind(
            plan.execution_kind,
            allow_trusted_live=bool(plan.allow_live_candidate or plan.trusted_live),
            trigger_kind=trigger_kind,
        )
        if live_error:
            raise AppError(live_error, code=40080, status_code=400)
        run_kind = "REPLAY"
        if trigger_kind != "INTERVAL" and (plan.allow_live_candidate or plan.trusted_live) and plan.execution_kind == "LIVE":
            run_kind = "LIVE"
        key = trigger_key_for(trigger_kind, slot=slot, event_key=event_key)
        existing = await self.session.scalar(
            select(EvalJob).where(EvalJob.plan_id == plan.id, EvalJob.trigger_key == key)
        )
        if existing is not None:
            return existing
        target = await self.session.get(EvalTarget, plan.target_id)
        if target is None:
            raise AppError("评测对象不存在", code=40461, status_code=404)
        idempotency = f"plan:{plan.id}:{key}"[:96]
        job = EvalJob(
            target_id=plan.target_id,
            tenant_id=plan.tenant_id,
            source_service=plan.source_service,
            source_dataset_id=target.source_dataset_id,
            source_experiment_id=target.source_experiment_id,
            source_dataset_version=plan.dataset_version_id or target.current_version,
            execution_kind=run_kind,
            status="QUEUED",
            triggered_by=principal.user_id or plan.created_by,
            idempotency_key=idempotency,
            config_snapshot={
                "requested": {
                    "plan_id": plan.id,
                    "dataset_version_id": plan.dataset_version_id,
                    "execution_kind": run_kind,
                    "eval_config": plan.eval_config,
                    "max_samples": plan.max_samples,
                    "token_budget": plan.token_budget,
                    "cost_budget": float(plan.cost_budget) if plan.cost_budget is not None else None,
                    "git_commit_sha": event_key if trigger_kind == "COMMIT" else None,
                },
                "runtime": {},
                "archived": {},
                "unknown": [],
            },
            plan_id=plan.id,
            trigger_kind=trigger_kind,
            trigger_key=key,
            git_commit_sha=event_key if trigger_kind == "COMMIT" else None,
            verification_class=verification_class_for(execution_kind=run_kind, replay_of_job_id=None),
            max_attempts=plan.max_retries + 1,
            token_budget=plan.token_budget,
            cost_budget=plan.cost_budget,
            estimated_usage=estimated_usage(plan.max_samples, plan.token_budget),
        )
        self.session.add(job)
        plan.last_triggered_at = now
        plan.updated_at = now
        if trigger_kind == "INTERVAL" and plan.next_run_at:
            plan.next_run_at = advance_next_run(plan.next_run_at, now, plan.interval_minutes)
        await AuditService(self.session).write(
            principal,
            action="EVAL_PLAN_TRIGGERED",
            target_type="eval_plan",
            target_id=str(plan.id),
            tenant_scope=[plan.tenant_id],
            detail={"trigger_kind": trigger_kind, "trigger_key": key},
        )
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            existing = await self.session.scalar(
                select(EvalJob).where(EvalJob.plan_id == plan.id, EvalJob.trigger_key == key)
            )
            return existing
        await self.session.refresh(job)
        return job

    async def dispatch_due(self, now: datetime | None = None) -> list[int]:
        """调度器调用：发现到期计划并入队。重复调度靠 trigger_key 唯一约束消化。"""
        current = now or datetime.now(UTC)
        job_ids: list[int] = []
        for plan in await self.due_plans(current):
            principal = _scheduler_principal(plan.created_by)
            try:
                job = await self._enqueue(
                    principal,
                    plan,
                    "INTERVAL",
                    slot=plan.next_run_at,
                    skip_frequency=True,
                )
            except AppError:
                continue
            if job is not None:
                job_ids.append(job.id)
        return job_ids


def _scheduler_principal(user_id: int) -> PlatformPrincipal:
    return PlatformPrincipal(
        user_id=user_id or 0,
        email="platform-scheduler@system",
        display_name="Platform Scheduler",
        platform_role="ADMIN",
        is_platform_admin=True,
        status="ACTIVE",
        permissions=["eval:run"],
    )


def new_manual_key() -> str:
    return uuid.uuid4().hex
