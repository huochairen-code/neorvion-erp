"""从真实运行数据发现回归候选。发现结果永远是 DRAFT，不能直接当作已确认样本。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redaction import redact
from app.models.data import RuntimeEvent
from app.models.evaluation import EvalCaseResult, EvalJob, EvalPlan, EvalRegressionCase
from app.models.observability import PlatformTrace
from app.models.security import SecurityEvent
from app.schemas.auth import PlatformPrincipal
from app.services.audit import AuditService
from app.services.eval_plans import EvalPlanService
from app.services.failure_taxonomy import (
    append_evidence_ref,
    auto_eligible_for_sample,
    classify_failure,
    similar_fingerprint,
)
from app.services.fix_lifecycle import can_transition_fix

_FAIL_STATUSES = {"FAILED", "ERROR", "TIMED_OUT", "TIMEOUT"}
_FAIL_EVENTS = {"agent_run", "tool_run", "skill_run", "task_run", "retrieval"}


def candidate_fingerprint(
    *,
    source_kind: str,
    tenant_id: int,
    source_service: str,
    trace_id: str,
    case_id: str,
    attribution: str,
) -> str:
    """同一 Trace 或同一失败类型去重。不跨租户合并。"""
    entity = trace_id or case_id or "unknown"
    return f"{source_kind}:{source_service}:{tenant_id}:{entity}:{attribution}"


def suspected_stage(event_type: str, attribution: str) -> str:
    mapping = {
        "tool_run": "TOOL",
        "skill_run": "SKILL",
        "agent_run": "AGENT",
        "retrieval": "RAG",
        "model_call": "MODEL",
        "task_run": "TASK",
    }
    if attribution in {"PERMISSION_DENIED", "TOOL_SELECTION_ERROR", "TOOL_EXECUTION_FAILURE"}:
        return attribution
    return mapping.get(event_type, attribution or "UNKNOWN")


class CandidateDiscoveryService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def scan(
        self,
        principal: PlatformPrincipal,
        tenant_ids: list[int],
        *,
        hours: int = 24,
        trigger_plans: bool = True,
    ) -> dict[str, int]:
        """扫描失败事件、评测失败样本和风险事件，生成 DRAFT 候选。"""
        since = datetime.now(UTC) - timedelta(hours=hours)
        created = 0
        updated = 0
        created += await self._from_events(principal, tenant_ids, since)
        created += await self._from_eval_failures(principal, tenant_ids, since)
        created += await self._from_security(principal, tenant_ids, since)
        created += await self._from_traces(principal, tenant_ids, since)
        created += await self._from_feedback(principal, tenant_ids, since)
        updated = 0
        await self.session.commit()
        triggered = 0
        if trigger_plans:
            triggered = await self._maybe_trigger_candidate_plans(principal, tenant_ids)
        return {"created_or_updated": created + updated, "plans_triggered": triggered}

    async def _upsert(
        self,
        principal: PlatformPrincipal,
        *,
        tenant_id: int,
        source_service: str,
        source_kind: str,
        question: str,
        failure_summary: str,
        detection_basis: str,
        suspected: str | None,
        attribution: str,
        trace_id: str = "",
        case_id: str = "",
        target_id: int | None = None,
        expected: dict[str, Any] | None = None,
        expected_tools: list[str] | None = None,
        expected_origin: str = "EMPTY",
        security_event_id: int | None = None,
        source_run_id: str | None = None,
        from_plan_id: int | None = None,
        actual_answer: str = "",
        runtime_versions: dict[str, Any] | None = None,
        request_id: str | None = None,
        job_result_class: str = "",
        hard_failed: bool = False,
    ) -> bool:
        if from_plan_id:
            # 评测自身失败不得再触发同类候选评测，避免回路。
            source_kind = f"{source_kind}_EVAL"
        failure_class = classify_failure(
            source_kind=source_kind,
            attribution=attribution,
            summary=failure_summary,
            job_result_class=job_result_class,
            hard_failed=hard_failed,
        )
        now = datetime.now(UTC)
        fp = similar_fingerprint(
            tenant_id=tenant_id,
            source_service=source_service,
            failure_class=failure_class,
            attribution=attribution,
            question=question,
        )
        occurrence = {
            "trace_id": trace_id or "",
            "run_id": source_run_id or "",
            "case_id": case_id or "",
            "request_id": request_id or "",
            "detected_at": now.isoformat(),
            "detection_basis": redact(detection_basis or "")[:300],
        }
        existing = await self.session.scalar(
            select(EvalRegressionCase).where(
                EvalRegressionCase.tenant_id == tenant_id,
                EvalRegressionCase.source_service == source_service,
                EvalRegressionCase.fingerprint == fp,
            )
        )
        if existing is None:
            existing = await self.session.scalar(
                select(EvalRegressionCase).where(
                    EvalRegressionCase.tenant_id == tenant_id,
                    EvalRegressionCase.source_service == source_service,
                    EvalRegressionCase.source_case_id == (case_id or ""),
                    EvalRegressionCase.source_trace_id == (trace_id or ""),
                )
            )
        if existing is not None:
            existing.occurrence_count = int(existing.occurrence_count or 1) + 1
            existing.fingerprint = existing.fingerprint or fp
            existing.detection_basis = detection_basis or existing.detection_basis
            existing.last_seen_at = now
            existing.failure_class = existing.failure_class or failure_class
            existing.evidence = append_evidence_ref(existing.evidence, occurrence)
            if existing.fix_status == "RELEASED" and can_transition_fix("RELEASED", "REOPENED"):
                existing.fix_status = "REOPENED"
            return False
        stmt = insert(EvalRegressionCase).values(
            tenant_id=tenant_id,
            source_service=source_service,
            target_id=target_id,
            source_case_id=case_id or "",
            source_trace_id=trace_id or "",
            question=redact(question or "")[:500],
            failure_summary=redact(failure_summary or "")[:500],
            expected=redact(expected or {}),
            expected_tools=list(expected_tools or []),
            failure_reason=failure_summary,
            attribution_code=attribution or "UNKNOWN",
            confirmation_status="DRAFT",
            created_by=principal.user_id,
            source_kind=source_kind,
            detection_basis=redact(detection_basis or "")[:500],
            suspected_stage=suspected,
            expected_origin=expected_origin,
            occurrence_count=1,
            fingerprint=fp,
            source_run_id=source_run_id,
            security_event_id=security_event_id,
            failure_class=failure_class,
            first_seen_at=now,
            last_seen_at=now,
            evidence=append_evidence_ref({}, occurrence),
            is_critical=failure_class == "SECURITY" or attribution in {"PERMISSION_DENIED", "TOOL_SELECTION_ERROR"},
            dataset_kind="SECURITY" if failure_class == "SECURITY" else "REGULAR",
            fix_status="DISCOVERED",
            actual_answer=redact(actual_answer or "")[:2000],
            runtime_versions=redact(runtime_versions or {}),
            request_id=request_id,
        )
        stmt = stmt.on_conflict_do_nothing(constraint="uq_platform_eval_regression")
        result = await self.session.execute(stmt)
        _ = auto_eligible_for_sample(failure_class, from_eval_loop=bool(from_plan_id))
        return bool(result.rowcount)

    async def _from_events(
        self, principal: PlatformPrincipal, tenant_ids: list[int], since: datetime
    ) -> int:
        rows = list(
            (
                await self.session.scalars(
                    select(RuntimeEvent)
                    .where(
                        RuntimeEvent.tenant_id.in_(tenant_ids),
                        RuntimeEvent.occurred_at >= since,
                        RuntimeEvent.event_type.in_(_FAIL_EVENTS),
                    )
                    .order_by(RuntimeEvent.id.desc())
                    .limit(200)
                )
            ).all()
        )
        count = 0
        for row in rows:
            payload = row.payload or {}
            if not _looks_failed(row.status, payload):
                continue
            added = await self._upsert(
                principal,
                tenant_id=row.tenant_id,
                source_service=row.source_service,
                source_kind="RUNTIME",
                question=str(payload.get("operation_name") or row.operation_name or row.event_type),
                failure_summary=str(payload.get("error_message") or payload.get("error_code") or row.status or "FAILED"),
                detection_basis=f"RuntimeEvent {row.event_type} status={row.status}",
                suspected=suspected_stage(row.event_type, str(payload.get("error_code") or "")),
                attribution=_attr_from_payload(payload),
                trace_id=row.trace_id or "",
                case_id=str(row.source_record_id),
                source_run_id=row.run_id,
            )
            count += int(added)
        return count

    async def _from_eval_failures(
        self, principal: PlatformPrincipal, tenant_ids: list[int], since: datetime
    ) -> int:
        jobs = list(
            (
                await self.session.scalars(
                    select(EvalJob).where(
                        EvalJob.tenant_id.in_(tenant_ids),
                        EvalJob.created_at >= since,
                    )
                )
            ).all()
        )
        count = 0
        for job in jobs:
            cases = list(
                (
                    await self.session.scalars(
                        select(EvalCaseResult).where(
                            EvalCaseResult.job_id == job.id,
                            EvalCaseResult.status == "FAILED",
                        )
                    )
                ).all()
            )
            for case in cases:
                added = await self._upsert(
                    principal,
                    tenant_id=job.tenant_id,
                    source_service=job.source_service,
                    source_kind="EVAL_CASE",
                    question=str((case.expected or {}).get("question") or case.source_case_id),
                    failure_summary=case.failure_reason or case.attribution_code,
                    detection_basis=f"EvalJob {job.id} case {case.source_case_id} FAILED",
                    suspected=case.attribution_code,
                    attribution=case.attribution_code,
                    trace_id=case.trace_id or "",
                    case_id=case.source_case_id,
                    target_id=job.target_id,
                    expected=case.expected,
                    from_plan_id=job.plan_id,
                    source_run_id=str(job.source_run_id or ""),
                    actual_answer=str((case.actual or {}).get("answer") or (case.actual or {}).get("output") or ""),
                    runtime_versions=(job.config_snapshot or {}).get("runtime")
                    if isinstance(job.config_snapshot, dict)
                    else {},
                    job_result_class=job.result_class or "",
                    hard_failed=bool(case.hard_failed),
                )
                count += int(added)
        return count

    async def _from_security(
        self, principal: PlatformPrincipal, tenant_ids: list[int], since: datetime
    ) -> int:
        rows = list(
            (
                await self.session.scalars(
                    select(SecurityEvent).where(
                        SecurityEvent.tenant_id.in_(tenant_ids),
                        SecurityEvent.occurred_at >= since,
                        SecurityEvent.status.in_({"OPEN", "IN_PROGRESS"}),
                    )
                    .order_by(SecurityEvent.id.desc())
                    .limit(200)
                )
            ).all()
        )
        count = 0
        for row in rows:
            added = await self._upsert(
                principal,
                tenant_id=row.tenant_id,
                source_service=row.source_service,
                source_kind="SECURITY",
                question=row.risk_type,
                failure_summary=row.detection_basis,
                detection_basis=f"SecurityEvent {row.id} {row.risk_type}",
                suspected="SECURITY",
                attribution="PERMISSION_DENIED" if "PERMISSION" in row.risk_type else "UNKNOWN",
                trace_id=row.trace_id or "",
                case_id=f"sec-{row.id}",
                security_event_id=row.id,
                source_run_id=row.run_id,
            )
            count += int(added)
        return count

    async def _from_traces(
        self, principal: PlatformPrincipal, tenant_ids: list[int], since: datetime
    ) -> int:
        rows = list(
            (
                await self.session.scalars(
                    select(PlatformTrace).where(
                        PlatformTrace.tenant_id.in_(tenant_ids),
                        PlatformTrace.started_at >= since,
                        PlatformTrace.status.in_(_FAIL_STATUSES),
                    )
                    .order_by(PlatformTrace.id.desc())
                    .limit(100)
                )
            ).all()
        )
        count = 0
        for row in rows:
            added = await self._upsert(
                principal,
                tenant_id=row.tenant_id,
                source_service=row.source_service,
                source_kind="TRACE",
                question=row.operation_name,
                failure_summary=row.error_message or row.error_type or row.status,
                detection_basis=f"Trace {row.trace_id} status={row.status}",
                suspected="AGENT",
                attribution="UNKNOWN",
                trace_id=row.trace_id,
                case_id=row.run_id or row.trace_id,
                source_run_id=row.run_id,
            )
            count += int(added)
        return count

    async def _from_feedback(
        self, principal: PlatformPrincipal, tenant_ids: list[int], since: datetime
    ) -> int:
        from app.models.governance_data import AiFeedback

        rows = list(
            (
                await self.session.scalars(
                    select(AiFeedback).where(
                        AiFeedback.tenant_id.in_(tenant_ids),
                        AiFeedback.rating == "DOWN",
                        AiFeedback.ingested_at >= since,
                    )
                )
            ).all()
        )
        count = 0
        for row in rows:
            added = await self._upsert(
                principal,
                tenant_id=row.tenant_id,
                source_service=row.source_service,
                source_kind="USER_FEEDBACK",
                question=row.user_question,
                failure_summary=row.reason or row.comment or "USER_FEEDBACK",
                detection_basis=f"AiFeedback {row.id} DOWN",
                suspected="ANSWER",
                attribution="UNKNOWN",
                trace_id=row.trace_id or "",
                case_id=f"feedback:{row.id}",
                source_run_id=row.run_id,
                actual_answer=row.assistant_answer,
                request_id=row.task_id,
            )
            count += int(added)
        return count

    async def _maybe_trigger_candidate_plans(
        self, principal: PlatformPrincipal, tenant_ids: list[int]
    ) -> int:
        plans = list(
            (
                await self.session.scalars(
                    select(EvalPlan).where(
                        EvalPlan.tenant_id.in_(tenant_ids),
                        EvalPlan.enabled.is_(True),
                        EvalPlan.paused.is_(False),
                        EvalPlan.trigger_kind == "CANDIDATE",
                    )
                )
            ).all()
        )
        triggered = 0
        service = EvalPlanService(self.session)
        for plan in plans:
            drafts = int(
                await self.session.scalar(
                    select(EvalRegressionCase.id)
                    .where(
                        EvalRegressionCase.tenant_id == plan.tenant_id,
                        EvalRegressionCase.confirmation_status == "DRAFT",
                        EvalRegressionCase.source_kind != "EVAL_CASE_EVAL",
                    )
                    .limit(1)
                )
                or 0
            )
            if not drafts:
                continue
            try:
                job = await service.trigger(
                    principal,
                    tenant_ids,
                    plan.id,
                    trigger_kind="CANDIDATE",
                    event_key=datetime.now(UTC).strftime("%Y%m%d%H"),
                )
            except Exception:
                continue
            if job is not None:
                triggered += 1
        return triggered

    async def from_security_event(
        self,
        principal: PlatformPrincipal,
        tenant_ids: list[int],
        event: SecurityEvent,
        *,
        target_id: int | None = None,
    ) -> EvalRegressionCase:
        await self._upsert(
            principal,
            tenant_id=event.tenant_id,
            source_service=event.source_service,
            source_kind="SECURITY",
            question=event.risk_type,
            failure_summary=event.detection_basis,
            detection_basis=f"人工从风险事件 {event.id} 创建",
            suspected="SECURITY",
            attribution="PERMISSION_DENIED" if "PERMISSION" in event.risk_type else "UNKNOWN",
            trace_id=event.trace_id or "",
            case_id=f"sec-{event.id}",
            target_id=target_id,
            security_event_id=event.id,
            source_run_id=event.run_id,
        )
        await self.session.commit()
        row = await self.session.scalar(
            select(EvalRegressionCase).where(
                EvalRegressionCase.tenant_id == event.tenant_id,
                EvalRegressionCase.source_service == event.source_service,
                EvalRegressionCase.source_case_id == f"sec-{event.id}",
                EvalRegressionCase.source_trace_id == (event.trace_id or ""),
            )
        )
        await AuditService(self.session).write(
            principal,
            action="SECURITY_EVAL_CASE_DRAFT",
            target_type="eval_regression",
            target_id=str(row.id if row else 0),
            tenant_scope=[event.tenant_id],
        )
        await self.session.commit()
        if row is None:
            from app.core.exceptions import AppError

            raise AppError("安全评测案例创建失败", code=50080, status_code=500)
        return row


def _looks_failed(status: str | None, payload: dict[str, Any]) -> bool:
    text = str(status or payload.get("status") or "").upper()
    if text in _FAIL_STATUSES:
        return True
    if payload.get("error_code") or payload.get("error_message"):
        return True
    return False


def _attr_from_payload(payload: dict[str, Any]) -> str:
    code = str(payload.get("error_code") or "")
    if "403" in code or "permission" in str(payload.get("error_message") or "").lower():
        return "PERMISSION_DENIED"
    if "timeout" in str(payload.get("error_message") or "").lower() or code.endswith("408"):
        return "EXECUTION_TIMEOUT"
    return "UNKNOWN"
