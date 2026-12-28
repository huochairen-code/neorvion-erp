"""AI 数据治理闭环：反馈入库、样本采集、清洗、标注、审核、发布。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Select, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients import copilot_client, knowledge_client
from app.core.exceptions import AppError
from app.core.redaction import redact, strip_io
from app.models.data import RuntimeEvent
from app.models.evaluation import EvalCaseResult, EvalJob, EvalTarget
from app.models.governance_data import (
    AiFeedback,
    GovernanceSample,
    SampleAnnotation,
    SampleCleanJob,
    SampleCleanRun,
    SamplePublication,
    SampleReview,
)
from app.models.observability import PlatformTrace
from app.schemas.auth import PlatformPrincipal
from app.services.annotations import (
    suggest_from_evidence,
    to_copilot_case,
    to_knowledge_case,
    validate_annotation,
)
from app.services.audit import AuditService
from app.services.cleaning import clean_snapshot, source_key
from app.services.sample_lifecycle import assert_transition, can_publish, can_relabel, can_review

_FAIL_STATUSES = {"FAILED", "ERROR", "TIMED_OUT", "TIMEOUT"}


class GovernanceDataService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert_feedback_payload(
        self, source_service: str, tenant_id: int, payload: dict[str, Any]
    ) -> AiFeedback:
        source_feedback_id = int(payload.get("feedback_id") or payload.get("source_feedback_id") or 0)
        if source_feedback_id <= 0:
            raise AppError("反馈缺少源 ID", code=40080, status_code=400)
        values = {
            "source_service": source_service,
            "tenant_id": tenant_id,
            "source_feedback_id": source_feedback_id,
            "user_id": int(payload.get("user_id") or 0),
            "conversation_id": payload.get("conversation_id"),
            "message_id": payload.get("message_id"),
            "task_id": str(payload.get("task_id") or "") or None,
            "run_id": str(payload.get("run_id") or "") or None,
            "trace_id": payload.get("trace_id"),
            "rating": payload.get("rating") or "DOWN",
            "reason": payload.get("reason"),
            "comment": str(payload.get("comment") or ""),
            "expected_answer": str(payload.get("expected_answer") or ""),
            "user_question": str(payload.get("user_question") or ""),
            "assistant_answer": str(payload.get("assistant_answer") or ""),
            "evidence": redact(payload),
            "updated_at": datetime.now(UTC),
            "ingested_at": datetime.now(UTC),
        }
        stmt = insert(AiFeedback).values(**values)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_platform_ai_feedback",
            set_={
                "rating": stmt.excluded.rating,
                "reason": stmt.excluded.reason,
                "comment": stmt.excluded.comment,
                "expected_answer": stmt.excluded.expected_answer,
                "user_question": stmt.excluded.user_question,
                "assistant_answer": stmt.excluded.assistant_answer,
                "evidence": stmt.excluded.evidence,
                "trace_id": stmt.excluded.trace_id,
                "run_id": stmt.excluded.run_id,
                "updated_at": stmt.excluded.updated_at,
                "ingested_at": stmt.excluded.ingested_at,
            },
        )
        await self.session.execute(stmt)
        row = await self.session.scalar(
            select(AiFeedback).where(
                AiFeedback.source_service == source_service,
                AiFeedback.tenant_id == tenant_id,
                AiFeedback.source_feedback_id == source_feedback_id,
            )
        )
        if row is None:
            raise AppError("反馈入库失败", code=50080, status_code=500)
        if row.rating == "DOWN":
            await self.collect_from_feedback(row, created_by=0)
        return row

    async def ingest_synced_feedbacks(self, source_service: str, tenant_id: int) -> int:
        rows = list(
            (
                await self.session.scalars(
                    select(RuntimeEvent).where(
                        RuntimeEvent.source_service == source_service,
                        RuntimeEvent.tenant_id == tenant_id,
                        RuntimeEvent.event_type.in_({"copilot.feedback", "knowledge.feedback"}),
                    )
                )
            ).all()
        )
        count = 0
        for event in rows:
            payload = dict(event.payload or {})
            payload.setdefault("trace_id", event.trace_id)
            payload.setdefault("run_id", event.run_id)
            await self.upsert_feedback_payload(source_service, tenant_id, payload)
            count += 1
        return count

    async def collect_from_feedback(self, feedback: AiFeedback, *, created_by: int) -> GovernanceSample:
        evidence = dict(feedback.evidence or {})
        kind = "RAG" if feedback.source_service == "knowledge" else "COPILOT"
        snapshot = {
            "user_question": feedback.user_question,
            "assistant_answer": feedback.assistant_answer,
            "expected_answer": feedback.expected_answer,
            "comment": feedback.comment,
            "reason": feedback.reason,
            "trace_id": feedback.trace_id,
            "run_id": feedback.run_id,
            "task_id": feedback.task_id,
            "conversation_id": feedback.conversation_id,
            "message_id": feedback.message_id,
            "source_kind": "USER_FEEDBACK",
            "source_record_id": str(feedback.id),
            "intent": evidence.get("intent"),
            "agent_route": evidence.get("agent_route"),
            "skill": evidence.get("skill"),
            "tool_runs": evidence.get("tool_runs") or [],
            "citations": evidence.get("citations") or [],
            "retrieval": evidence.get("retrieval"),
            "model": evidence.get("model"),
        }
        return await self._upsert_sample(
            tenant_id=feedback.tenant_id,
            source_service=feedback.source_service,
            source_kind="USER_FEEDBACK",
            sample_kind=kind,
            source_record_id=f"feedback:{feedback.id}",
            snapshot=snapshot,
            created_by=created_by,
            feedback_id=feedback.id,
            trace_id=feedback.trace_id,
            run_id=feedback.run_id,
        )

    async def collect_from_trace(
        self,
        principal: PlatformPrincipal,
        tenant_ids: list[int],
        *,
        source_service: str,
        tenant_id: int,
        trace_id: str,
        note: str = "",
    ) -> GovernanceSample:
        if tenant_id not in tenant_ids:
            raise AppError("无权访问该租户", code=40310, status_code=403)
        trace = await self.session.scalar(
            select(PlatformTrace).where(
                PlatformTrace.source_service == source_service,
                PlatformTrace.tenant_id == tenant_id,
                PlatformTrace.trace_id == trace_id,
            )
        )
        if trace is None:
            raise AppError("来源 Trace 不存在", code=40480, status_code=404)
        attrs = dict(trace.attributes or {})
        snapshot = {
            "user_question": attrs.get("question") or attrs.get("query") or note or trace.operation_name,
            "assistant_answer": attrs.get("answer") or trace.error_message or "",
            "trace_id": trace.trace_id,
            "run_id": trace.run_id,
            "source_kind": "TRACE_MANUAL",
            "source_record_id": str(trace.id),
            "status": trace.status,
            "execution_result": {
                "status": trace.status,
                "error_message": trace.error_message,
                "duration_ms": trace.duration_ms,
            },
            "model": {"name": trace.model_name},
        }
        sample = await self._upsert_sample(
            tenant_id=tenant_id,
            source_service=source_service,
            source_kind="TRACE_MANUAL",
            sample_kind="RAG" if source_service == "knowledge" else "COPILOT",
            source_record_id=f"trace:{trace.id}",
            snapshot=snapshot,
            created_by=principal.user_id,
            trace_id=trace.trace_id,
            run_id=trace.run_id,
        )
        await self._audit(principal, "GOVERNANCE_COLLECT_TRACE", sample)
        await self.session.commit()
        await self.session.refresh(sample)
        return sample

    async def collect_manual(
        self,
        principal: PlatformPrincipal,
        tenant_ids: list[int],
        payload: dict[str, Any],
    ) -> GovernanceSample:
        tenant_id = int(payload.get("tenant_id") or 0)
        if tenant_id not in tenant_ids:
            raise AppError("无权访问该租户", code=40310, status_code=403)
        source_service = str(payload.get("source_service") or "copilot")
        question = str(payload.get("user_question") or "").strip()
        if not question:
            raise AppError("手工样本必须包含用户问题", code=40081, status_code=400)
        sample_kind = str(payload.get("sample_kind") or ("RAG" if source_service == "knowledge" else "COPILOT"))
        source_record_id = str(payload.get("source_record_id") or f"manual:{principal.user_id}:{question[:24]}")
        snapshot = {
            "user_question": question,
            "assistant_answer": str(payload.get("actual_answer") or ""),
            "expected_answer": str(payload.get("expected_answer") or ""),
            "trace_id": payload.get("trace_id"),
            "run_id": payload.get("run_id"),
            "source_kind": "MANUAL_IMPORT",
            "source_record_id": source_record_id,
            "intent": payload.get("intent"),
            "tool_runs": payload.get("tool_runs") or [],
            "citations": payload.get("citations") or [],
        }
        sample = await self._upsert_sample(
            tenant_id=tenant_id,
            source_service=source_service,
            source_kind="MANUAL_IMPORT",
            sample_kind=sample_kind,
            source_record_id=source_record_id,
            snapshot=snapshot,
            created_by=principal.user_id,
            trace_id=payload.get("trace_id"),
            run_id=str(payload.get("run_id") or "") or None,
        )
        await self._audit(principal, "GOVERNANCE_COLLECT_MANUAL", sample)
        await self.session.commit()
        await self.session.refresh(sample)
        return sample

    async def ingest_failures(self, principal: PlatformPrincipal, tenant_ids: list[int], *, hours: int = 24) -> int:
        since = datetime.now(UTC) - timedelta(hours=hours)
        created = 0
        events = list(
            (
                await self.session.scalars(
                    select(RuntimeEvent).where(
                        RuntimeEvent.tenant_id.in_(tenant_ids),
                        RuntimeEvent.occurred_at >= since,
                        RuntimeEvent.status.in_(_FAIL_STATUSES),
                        RuntimeEvent.event_type.in_({"agent_run", "tool_run", "retrieval", "copilot.agent_run", "copilot.tool_run", "knowledge.retrieval"}),
                    )
                )
            ).all()
        )
        for event in events:
            payload = dict(event.payload or {})
            kind = "TOOL_FAILURE" if "tool" in event.event_type else "RAG_QUALITY" if "retrieval" in event.event_type else "AGENT_FAILURE"
            sample_kind = "RAG" if event.source_service == "knowledge" else "COPILOT"
            await self._upsert_sample(
                tenant_id=event.tenant_id,
                source_service=event.source_service,
                source_kind=kind,
                sample_kind=sample_kind,
                source_record_id=f"{event.event_type}:{event.source_record_id}",
                snapshot={
                    "user_question": payload.get("query") or payload.get("input_summary") or payload.get("operation_name") or event.operation_name or "",
                    "assistant_answer": payload.get("output_summary") or payload.get("error") or event.status or "",
                    "trace_id": event.trace_id,
                    "run_id": event.run_id,
                    "source_kind": kind,
                    "source_record_id": event.source_record_id,
                    "execution_result": {"status": event.status, "event_type": event.event_type},
                    "tool_runs": [{"tool_name": payload.get("tool_name"), "status": event.status}] if payload.get("tool_name") else [],
                },
                created_by=principal.user_id,
                trace_id=event.trace_id,
                run_id=event.run_id,
            )
            created += 1
        cases = list(
            (
                await self.session.scalars(
                    select(EvalCaseResult)
                    .join(EvalJob, EvalJob.id == EvalCaseResult.job_id)
                    .where(
                        EvalJob.tenant_id.in_(tenant_ids),
                        EvalCaseResult.status.in_(_FAIL_STATUSES | {"FAIL", "FAILED"}),
                        EvalJob.created_at >= since,
                    )
                )
            ).all()
        )
        for case in cases:
            job = await self.session.get(EvalJob, case.job_id)
            if job is None or job.tenant_id not in tenant_ids:
                continue
            expected = dict(case.expected or {})
            actual = dict(case.actual or {})
            await self._upsert_sample(
                tenant_id=job.tenant_id,
                source_service=job.source_service,
                source_kind="EVAL_FAILURE",
                sample_kind="RAG" if job.source_service == "knowledge" else "COPILOT",
                source_record_id=f"eval:{job.id}:{case.source_case_id}",
                snapshot={
                    "user_question": expected.get("user_input") or expected.get("question") or case.source_case_id,
                    "assistant_answer": str(actual.get("answer") or actual.get("output") or case.failure_reason or ""),
                    "trace_id": case.trace_id,
                    "run_id": str(job.source_run_id or job.id),
                    "source_kind": "EVAL_FAILURE",
                    "source_record_id": case.source_case_id,
                    "execution_result": {"status": case.status, "metrics": case.metrics},
                },
                created_by=principal.user_id,
                trace_id=case.trace_id,
                run_id=str(job.source_run_id or "") or None,
            )
            created += 1
        await self.session.commit()
        return created

    async def enqueue_clean(self, principal: PlatformPrincipal, tenant_ids: list[int], sample_id: int) -> SampleCleanJob:
        sample = await self._get_sample(sample_id, tenant_ids)
        if sample.status == "PUBLISHED":
            raise AppError("已发布样本不能重新清洗改写", code=40981, status_code=409)
        assert_transition(sample.status, "CLEANING")
        sample.status = "CLEANING"
        sample.lock_version += 1
        sample.updated_at = datetime.now(UTC)
        job = SampleCleanJob(sample_id=sample.id, tenant_id=sample.tenant_id, status="QUEUED")
        self.session.add(job)
        await self._audit(principal, "GOVERNANCE_CLEAN_ENQUEUE", sample)
        await self.session.commit()
        await self.session.refresh(job)
        return job

    async def execute_clean_job(self, job_id: int) -> SampleCleanJob:
        job = await self.session.get(SampleCleanJob, job_id)
        if job is None:
            raise AppError("清洗任务不存在", code=40482, status_code=404)
        sample = await self.session.get(GovernanceSample, job.sample_id)
        if sample is None:
            job.status = "FAILED"
            job.error_message = "样本已删除"
            job.finished_at = datetime.now(UTC)
            await self.session.commit()
            return job
        job.status = "RUNNING"
        job.attempt += 1
        job.started_at = datetime.now(UTC)
        await self.session.flush()
        try:
            result = clean_snapshot(
                {
                    **(sample.original_snapshot or {}),
                    "user_question": sample.user_question,
                    "assistant_answer": sample.actual_answer,
                    "source_kind": sample.source_kind,
                    "run_id": sample.run_id,
                    "trace_id": sample.trace_id,
                    "source_record_id": sample.source_record_id,
                }
            )
            run = SampleCleanRun(
                sample_id=sample.id,
                job_id=job.id,
                rule_version=str(result["rule_version"]),
                result=str(result["result"]),
                issues=list(result["issues"]),
                cleaned_snapshot=dict(result["cleaned_snapshot"]),
                reject_reason=result.get("reject_reason"),
            )
            self.session.add(run)
            sample.cleaned_snapshot = dict(result["cleaned_snapshot"])
            sample.quality_issues = list(result["issues"])
            sample.clean_rule_version = str(result["rule_version"])
            sample.contains_dynamic_facts = bool(result["contains_dynamic_facts"])
            sample.redaction_failed = bool(result["redaction_failed"])
            sample.content_hash = str(result["content_hash"])
            sample.last_error = result.get("reject_reason")
            duplicate = await self._find_duplicate(sample)
            if duplicate is not None:
                sample.duplicate_of_id = duplicate.id
                sample.quality_issues = list(sample.quality_issues) + [
                    {"code": "DUPLICATE_SOURCE_OR_HASH", "message": f"与样本 {duplicate.id} 重复"}
                ]
            if result["result"] == "REJECTED" or sample.redaction_failed:
                sample.status = assert_transition("CLEANING", "INVALID")
            elif result["result"] == "INVALID":
                sample.status = assert_transition("CLEANING", "INVALID")
            else:
                sample.status = assert_transition("CLEANING", "PENDING_LABEL")
            sample.lock_version += 1
            sample.updated_at = datetime.now(UTC)
            job.status = "SUCCESS"
            job.finished_at = datetime.now(UTC)
            job.error_message = None
        except Exception as exc:  # noqa: BLE001
            job.status = "FAILED"
            job.error_message = str(exc)[:500]
            job.finished_at = datetime.now(UTC)
            if job.attempt < job.max_attempts:
                sample.status = "CLEAN_FAILED"
                sample.last_error = job.error_message
            else:
                sample.status = "CLEAN_FAILED"
                sample.last_error = job.error_message
            sample.lock_version += 1
            sample.updated_at = datetime.now(UTC)
        await self.session.commit()
        await self.session.refresh(job)
        return job

    async def retry_clean(self, principal: PlatformPrincipal, tenant_ids: list[int], job_id: int) -> SampleCleanJob:
        job = await self.session.get(SampleCleanJob, job_id)
        if job is None:
            raise AppError("清洗任务不存在", code=40482, status_code=404)
        sample = await self._get_sample(job.sample_id, tenant_ids)
        if job.status != "FAILED" and sample.status != "CLEAN_FAILED":
            raise AppError("当前状态不可重试清洗", code=40982, status_code=409)
        return await self.enqueue_clean(principal, tenant_ids, sample.id)

    async def annotate(
        self,
        principal: PlatformPrincipal,
        tenant_ids: list[int],
        sample_id: int,
        payload: dict[str, Any],
        *,
        expected_version: int | None,
        origin: str = "HUMAN",
        confirmed: bool = True,
        submit_review: bool = False,
    ) -> GovernanceSample:
        sample = await self._get_sample(sample_id, tenant_ids, lock=True)
        if expected_version is not None and sample.lock_version != expected_version:
            raise AppError("样本已被其他人更新，请刷新后重试", code=40970, status_code=409)
        if sample.status == "PUBLISHED":
            raise AppError("已发布样本不能改标注，以免破坏历史评测", code=40983, status_code=409)
        if not can_relabel(sample.status) and sample.status not in {"PENDING_LABEL", "LABELED"}:
            raise AppError("当前状态不可标注", code=40984, status_code=409)
        if origin in {"LLM_ASSIST", "RULE_ASSIST"} and confirmed:
            raise AppError("AI 预标注必须人工确认后才能作为正式标注", code=40084, status_code=400)
        try:
            annotation = validate_annotation(sample.sample_kind, payload, confirmed=confirmed and origin == "HUMAN")
        except ValueError as exc:
            raise AppError(str(exc), code=40085, status_code=400) from exc
        row = SampleAnnotation(
            sample_id=sample.id,
            origin=origin,
            confirmed=confirmed and origin == "HUMAN",
            payload=annotation,
            actor_user_id=principal.user_id,
        )
        self.session.add(row)
        if origin == "HUMAN" and confirmed:
            if sample.status == "PENDING_LABEL":
                sample.status = assert_transition(sample.status, "LABELED")
            if submit_review:
                sample.status = assert_transition(sample.status, "PENDING_REVIEW")
        sample.lock_version += 1
        sample.updated_at = datetime.now(UTC)
        await self._audit(principal, "GOVERNANCE_ANNOTATE", sample, {"origin": origin, "confirmed": row.confirmed})
        await self.session.commit()
        await self.session.refresh(sample)
        return sample

    async def suggest(self, principal: PlatformPrincipal, tenant_ids: list[int], sample_id: int) -> dict[str, Any]:
        sample = await self._get_sample(sample_id, tenant_ids)
        snapshot = {**(sample.cleaned_snapshot or sample.original_snapshot or {})}
        suggestion = suggest_from_evidence(sample.sample_kind, snapshot)
        await self.annotate(
            principal,
            tenant_ids,
            sample_id,
            suggestion,
            expected_version=sample.lock_version,
            origin="RULE_ASSIST",
            confirmed=False,
        )
        return {"origin": "RULE_ASSIST", "confirmed": False, "payload": suggestion}

    async def review(
        self,
        principal: PlatformPrincipal,
        tenant_ids: list[int],
        sample_id: int,
        *,
        decision: str,
        comment: str = "",
        expected_version: int | None,
    ) -> GovernanceSample:
        sample = await self._get_sample(sample_id, tenant_ids, lock=True)
        if expected_version is not None and sample.lock_version != expected_version:
            raise AppError("样本已被其他人更新，请刷新后重试", code=40970, status_code=409)
        if decision not in {"APPROVE", "REJECT", "RELABEL", "ARCHIVE"}:
            raise AppError("审核决定无效", code=40086, status_code=400)
        latest = await self._latest_human_annotation(sample.id)
        if decision == "APPROVE":
            if not can_review(sample.status):
                raise AppError("未标注完成的样本不能审核通过", code=40985, status_code=409)
            if latest is None or not latest.confirmed:
                raise AppError("审核通过前必须有人工确认的标注", code=40087, status_code=400)
            target = "APPROVED"
            if sample.status == "LABELED":
                sample.status = assert_transition(sample.status, "PENDING_REVIEW")
            sample.status = assert_transition(sample.status, target)
        elif decision == "REJECT":
            sample.status = assert_transition(sample.status, "REJECTED")
        elif decision == "RELABEL":
            sample.status = "PENDING_LABEL"
        else:
            sample.status = assert_transition(sample.status, "ARCHIVED")
        self.session.add(
            SampleReview(
                sample_id=sample.id,
                decision=decision,
                comment=comment,
                actor_user_id=principal.user_id,
            )
        )
        sample.lock_version += 1
        sample.updated_at = datetime.now(UTC)
        await self._audit(principal, f"GOVERNANCE_REVIEW_{decision}", sample)
        await self.session.commit()
        await self.session.refresh(sample)
        return sample

    async def publish(
        self,
        principal: PlatformPrincipal,
        tenant_ids: list[int],
        sample_id: int,
        *,
        target_id: int,
        freeze: bool = True,
        expected_version: int | None,
    ) -> SamplePublication:
        sample = await self._get_sample(sample_id, tenant_ids, lock=True)
        if expected_version is not None and sample.lock_version != expected_version:
            raise AppError("样本已被其他人更新，请刷新后重试", code=40970, status_code=409)
        if not can_publish(sample.status) and sample.status != "PUBLISHED":
            raise AppError("未审核通过的样本不能进入正式评测集", code=40986, status_code=409)
        existing = await self.session.scalar(
            select(SamplePublication).where(
                SamplePublication.sample_id == sample.id,
                SamplePublication.target_id == target_id,
            )
        )
        if existing is not None:
            return existing
        target = await self.session.get(EvalTarget, target_id)
        if target is None or target.tenant_id not in tenant_ids:
            raise AppError("评测对象不存在或不可访问", code=40461, status_code=404)
        if target.tenant_id != sample.tenant_id:
            raise AppError("不能把样本发布到其他租户的评测集", code=40311, status_code=403)
        if target.status == "ARCHIVED":
            raise AppError("不能写入已归档评测对象", code=40987, status_code=409)
        annotation = await self._latest_human_annotation(sample.id)
        if annotation is None or not annotation.confirmed:
            raise AppError("发布前必须有人工确认标注", code=40087, status_code=400)
        external_key = f"gov-{sample.id}-{sample.source_record_id}"[:96]
        version_id: int | None = None
        if target.source_service == "copilot":
            case_payload = to_copilot_case(
                {
                    "id": sample.id,
                    "source_kind": sample.source_kind,
                    "user_question": sample.user_question,
                    "trace_id": sample.trace_id,
                    "run_id": sample.run_id,
                    "contains_dynamic_facts": sample.contains_dynamic_facts,
                },
                annotation.payload,
                external_key,
            )
            await copilot_client.post(
                f"/api/v1/internal/platform/evaluation/datasets/{target.source_dataset_id}/cases",
                tenant_id=sample.tenant_id,
                params={"actor_user_id": principal.user_id},
                json=case_payload,
            )
            if freeze:
                version = await copilot_client.post(
                    f"/api/v1/internal/platform/evaluation/datasets/{target.source_dataset_id}/freeze",
                    tenant_id=sample.tenant_id,
                    params={"actor_user_id": principal.user_id},
                )
                version_id = int(version.get("id") or version.get("version") or 0) or None
                target.current_version = version_id or target.current_version
        elif target.source_service == "knowledge":
            case_payload = to_knowledge_case(
                {
                    "id": sample.id,
                    "source_kind": sample.source_kind,
                    "user_question": sample.user_question,
                },
                annotation.payload,
                external_key,
            )
            await knowledge_client.post(
                f"/api/v1/internal/platform/evaluation/datasets/{target.source_dataset_id}/cases",
                tenant_id=sample.tenant_id,
                params={"actor_user_id": principal.user_id},
                json=case_payload,
            )
            if freeze:
                version = await knowledge_client.post(
                    f"/api/v1/internal/platform/evaluation/datasets/{target.source_dataset_id}/freeze",
                    tenant_id=sample.tenant_id,
                    params={"actor_user_id": principal.user_id},
                )
                version_id = int(version.get("version") or version.get("id") or 0) or None
                target.current_version = version_id or target.current_version
        else:
            raise AppError("该来源暂不支持发布到评测集", code=40070, status_code=400)
        if sample.status == "APPROVED":
            sample.status = assert_transition(sample.status, "PUBLISHED")
        sample.lock_version += 1
        sample.updated_at = datetime.now(UTC)
        pub = SamplePublication(
            sample_id=sample.id,
            tenant_id=sample.tenant_id,
            target_id=target.id,
            source_service=target.source_service,
            source_dataset_id=target.source_dataset_id,
            source_case_id=external_key,
            source_dataset_version=version_id,
            frozen=freeze,
            actor_user_id=principal.user_id,
        )
        self.session.add(pub)
        if sample.regression_case_id:
            from app.models.evaluation import EvalRegressionCase
            from app.services.fix_lifecycle import can_transition_fix

            case = await self.session.get(EvalRegressionCase, sample.regression_case_id)
            if case is not None and can_transition_fix(case.fix_status or "TRIAGED", "DATASET_READY"):
                case.fix_status = "DATASET_READY"
                case.dataset_version_id = version_id
        await self._audit(principal, "GOVERNANCE_PUBLISH", sample, {"target_id": target.id, "freeze": freeze})
        await self.session.commit()
        await self.session.refresh(pub)
        return pub

    async def list_feedbacks(
        self,
        tenant_ids: list[int],
        page: int,
        page_size: int,
        *,
        rating: str | None = None,
        source_service: str | None = None,
        reason: str | None = None,
    ) -> tuple[list[AiFeedback], int]:
        filters = [AiFeedback.tenant_id.in_(tenant_ids)]
        if rating:
            filters.append(AiFeedback.rating == rating)
        if source_service:
            filters.append(AiFeedback.source_service == source_service)
        if reason:
            filters.append(AiFeedback.reason == reason)
        total = int(await self.session.scalar(select(func.count()).select_from(AiFeedback).where(*filters)) or 0)
        rows = list(
            (
                await self.session.scalars(
                    select(AiFeedback)
                    .where(*filters)
                    .order_by(AiFeedback.id.desc())
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            ).all()
        )
        return rows, total

    async def list_samples(
        self,
        tenant_ids: list[int],
        page: int,
        page_size: int,
        *,
        status: str | None = None,
        source_kind: str | None = None,
        source_service: str | None = None,
        q: str | None = None,
    ) -> tuple[list[GovernanceSample], int]:
        stmt = self._sample_filters(tenant_ids, status, source_kind, source_service, q)
        total = int(await self.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        rows = list(
            (
                await self.session.scalars(
                    stmt.order_by(GovernanceSample.id.desc()).offset((page - 1) * page_size).limit(page_size)
                )
            ).all()
        )
        return rows, total

    async def get_sample(
        self, principal: PlatformPrincipal, tenant_ids: list[int], sample_id: int
    ) -> dict[str, Any]:
        sample = await self._get_sample(sample_id, tenant_ids)
        annotations = list(
            (
                await self.session.scalars(
                    select(SampleAnnotation)
                    .where(SampleAnnotation.sample_id == sample.id)
                    .order_by(SampleAnnotation.id.desc())
                )
            ).all()
        )
        reviews = list(
            (
                await self.session.scalars(
                    select(SampleReview).where(SampleReview.sample_id == sample.id).order_by(SampleReview.id.desc())
                )
            ).all()
        )
        cleans = list(
            (
                await self.session.scalars(
                    select(SampleCleanRun)
                    .where(SampleCleanRun.sample_id == sample.id)
                    .order_by(SampleCleanRun.id.desc())
                )
            ).all()
        )
        pubs = list(
            (
                await self.session.scalars(
                    select(SamplePublication).where(SamplePublication.sample_id == sample.id)
                )
            ).all()
        )
        include_io = principal.can_view_sensitive
        original = sample.original_snapshot if include_io else strip_io(sample.original_snapshot)
        cleaned = sample.cleaned_snapshot if include_io else strip_io(sample.cleaned_snapshot)
        return {
            "sample": self.sample_out(sample, include_io=include_io),
            "original_snapshot": original,
            "cleaned_snapshot": cleaned,
            "annotations": [
                {
                    "id": item.id,
                    "origin": item.origin,
                    "confirmed": item.confirmed,
                    "payload": item.payload,
                    "actor_user_id": item.actor_user_id,
                    "created_at": item.created_at.isoformat() if item.created_at else None,
                }
                for item in annotations
            ],
            "reviews": [
                {
                    "id": item.id,
                    "decision": item.decision,
                    "comment": item.comment,
                    "actor_user_id": item.actor_user_id,
                    "created_at": item.created_at.isoformat() if item.created_at else None,
                }
                for item in reviews
            ],
            "clean_runs": [
                {
                    "id": item.id,
                    "rule_version": item.rule_version,
                    "result": item.result,
                    "issues": item.issues,
                    "reject_reason": item.reject_reason,
                    "created_at": item.created_at.isoformat() if item.created_at else None,
                }
                for item in cleans
            ],
            "publications": [
                {
                    "id": item.id,
                    "target_id": item.target_id,
                    "source_dataset_id": item.source_dataset_id,
                    "source_case_id": item.source_case_id,
                    "source_dataset_version": item.source_dataset_version,
                    "frozen": item.frozen,
                    "created_at": item.created_at.isoformat() if item.created_at else None,
                }
                for item in pubs
            ],
        }

    async def dashboard(
        self,
        tenant_ids: list[int],
        *,
        source_service: str | None = None,
        days: int = 30,
    ) -> dict[str, Any]:
        since = datetime.now(UTC) - timedelta(days=days)
        fb_filters = [AiFeedback.tenant_id.in_(tenant_ids), AiFeedback.created_at >= since]
        sample_filters = [GovernanceSample.tenant_id.in_(tenant_ids), GovernanceSample.created_at >= since]
        if source_service:
            fb_filters.append(AiFeedback.source_service == source_service)
            sample_filters.append(GovernanceSample.source_service == source_service)
        total = int(await self.session.scalar(select(func.count()).select_from(AiFeedback).where(*fb_filters)) or 0)
        up = int(
            await self.session.scalar(
                select(func.count()).select_from(AiFeedback).where(*fb_filters, AiFeedback.rating == "UP")
            )
            or 0
        )
        down = int(
            await self.session.scalar(
                select(func.count()).select_from(AiFeedback).where(*fb_filters, AiFeedback.rating == "DOWN")
            )
            or 0
        )
        reasons = list(
            (
                await self.session.execute(
                    select(AiFeedback.reason, func.count())
                    .where(*fb_filters, AiFeedback.rating == "DOWN")
                    .group_by(AiFeedback.reason)
                )
            ).all()
        )
        status_rows = list(
            (
                await self.session.execute(
                    select(GovernanceSample.status, func.count()).where(*sample_filters).group_by(GovernanceSample.status)
                )
            ).all()
        )
        by_status = {str(status): int(count) for status, count in status_rows}
        sample_total = sum(by_status.values())
        cleaned = by_status.get("PENDING_LABEL", 0) + by_status.get("LABELED", 0) + by_status.get(
            "PENDING_REVIEW", 0
        ) + by_status.get("APPROVED", 0) + by_status.get("PUBLISHED", 0)
        clean_attempted = (
            cleaned
            + by_status.get("CLEAN_FAILED", 0)
            + by_status.get("INVALID", 0)
            + by_status.get("CLEANING", 0)
        )
        labeled = (
            by_status.get("LABELED", 0)
            + by_status.get("PENDING_REVIEW", 0)
            + by_status.get("APPROVED", 0)
            + by_status.get("PUBLISHED", 0)
        )
        reviewed = by_status.get("APPROVED", 0) + by_status.get("PUBLISHED", 0) + by_status.get("REJECTED", 0)
        approved = by_status.get("APPROVED", 0) + by_status.get("PUBLISHED", 0)
        published = by_status.get("PUBLISHED", 0)
        tenant_rows = list(
            (
                await self.session.execute(
                    select(GovernanceSample.tenant_id, GovernanceSample.source_service, func.count())
                    .where(*sample_filters)
                    .group_by(GovernanceSample.tenant_id, GovernanceSample.source_service)
                )
            ).all()
        )
        return {
            "window_days": days,
            "tenant_ids": tenant_ids,
            "source_service": source_service,
            "definitions": {
                "thumbs_up_rate": "UP / 反馈总数；无反馈时为 null",
                "thumbs_down_rate": "DOWN / 反馈总数；无反馈时为 null",
                "clean_pass_rate": "进入 PENDING_LABEL 及之后状态 / 已发起清洗的样本",
                "label_complete_rate": "LABELED 及之后 / PENDING_LABEL 及之后",
                "review_pass_rate": "APPROVED+PUBLISHED / 已审核（含驳回）",
                "publish_rate": "PUBLISHED / 全部样本",
            },
            "feedback_total": total,
            "thumbs_up": up,
            "thumbs_down": down,
            "thumbs_up_rate": (up / total) if total else None,
            "thumbs_down_rate": (down / total) if total else None,
            "reason_distribution": [{"reason": reason or "UNKNOWN", "count": int(count)} for reason, count in reasons],
            "sample_total": sample_total,
            "by_status": by_status,
            "pending_governance": by_status.get("COLLECTED", 0)
            + by_status.get("CLEANING", 0)
            + by_status.get("CLEAN_FAILED", 0)
            + by_status.get("PENDING_LABEL", 0)
            + by_status.get("LABELED", 0)
            + by_status.get("PENDING_REVIEW", 0),
            "clean_pass_rate": (cleaned / clean_attempted) if clean_attempted else None,
            "label_complete_rate": (
                labeled
                / (
                    labeled
                    + by_status.get("PENDING_LABEL", 0)
                )
                if (labeled + by_status.get("PENDING_LABEL", 0))
                else None
            ),
            "review_pass_rate": (approved / reviewed) if reviewed else None,
            "published_count": published,
            "publish_rate": (published / sample_total) if sample_total else None,
            "by_tenant_service": [
                {"tenant_id": int(tenant_id), "source_service": service, "count": int(count)}
                for tenant_id, service, count in tenant_rows
            ],
        }

    def sample_out(self, row: GovernanceSample, *, include_io: bool = True) -> dict[str, Any]:
        question = row.user_question if include_io else "[REDACTED_IO]"
        answer = row.actual_answer if include_io else "[REDACTED_IO]"
        return {
            "id": row.id,
            "tenant_id": row.tenant_id,
            "source_service": row.source_service,
            "source_kind": row.source_kind,
            "sample_kind": row.sample_kind,
            "status": row.status,
            "lock_version": row.lock_version,
            "user_question": question,
            "actual_answer": answer,
            "trace_id": row.trace_id,
            "run_id": row.run_id,
            "quality_issues": row.quality_issues,
            "contains_dynamic_facts": row.contains_dynamic_facts,
            "redaction_failed": row.redaction_failed,
            "duplicate_of_id": row.duplicate_of_id,
            "assigned_to": row.assigned_to,
            "last_error": row.last_error,
            "feedback_id": row.feedback_id,
            "severity": getattr(row, "severity", None),
            "root_cause": getattr(row, "root_cause", None),
            "is_critical": getattr(row, "is_critical", False),
            "dataset_kind": getattr(row, "dataset_kind", None),
            "regression_case_id": getattr(row, "regression_case_id", None),
            "occurrence_count": getattr(row, "occurrence_count", 1),
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }

    async def _upsert_sample(
        self,
        *,
        tenant_id: int,
        source_service: str,
        source_kind: str,
        sample_kind: str,
        source_record_id: str,
        snapshot: dict[str, Any],
        created_by: int,
        feedback_id: int | None = None,
        trace_id: str | None = None,
        run_id: str | None = None,
    ) -> GovernanceSample:
        key = source_key(
            source_kind=source_kind,
            source_service=source_service,
            tenant_id=tenant_id,
            source_record_id=source_record_id,
        )
        existing = await self.session.scalar(select(GovernanceSample).where(GovernanceSample.source_key == key))
        safe_snapshot = redact(snapshot)
        question = str(snapshot.get("user_question") or "")
        answer = str(snapshot.get("assistant_answer") or "")
        if existing is not None:
            if existing.status == "PUBLISHED":
                return existing
            existing.original_snapshot = safe_snapshot
            existing.user_question = question
            existing.actual_answer = answer
            existing.evidence_refs = {
                "trace_id": trace_id,
                "run_id": run_id,
                "feedback_id": feedback_id,
            }
            existing.updated_at = datetime.now(UTC)
            return existing
        row = GovernanceSample(
            tenant_id=tenant_id,
            source_service=source_service,
            source_kind=source_kind,
            sample_kind=sample_kind,
            source_key=key,
            source_record_id=source_record_id,
            status="COLLECTED",
            user_question=question,
            actual_answer=answer,
            original_snapshot=safe_snapshot,
            evidence_refs={"trace_id": trace_id, "run_id": run_id, "feedback_id": feedback_id},
            feedback_id=feedback_id,
            trace_id=trace_id,
            run_id=str(run_id) if run_id else None,
            created_by=created_by,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def _find_duplicate(self, sample: GovernanceSample) -> GovernanceSample | None:
        if not sample.content_hash:
            return None
        return await self.session.scalar(
            select(GovernanceSample).where(
                GovernanceSample.tenant_id == sample.tenant_id,
                GovernanceSample.content_hash == sample.content_hash,
                GovernanceSample.id != sample.id,
                GovernanceSample.status.notin_({"ARCHIVED", "INVALID"}),
            )
        )

    async def _get_sample(self, sample_id: int, tenant_ids: list[int], *, lock: bool = False) -> GovernanceSample:
        stmt = select(GovernanceSample).where(GovernanceSample.id == sample_id)
        if lock:
            stmt = stmt.with_for_update()
        row = await self.session.scalar(stmt)
        if row is None or row.tenant_id not in tenant_ids:
            raise AppError("样本不存在或不可访问", code=40483, status_code=404)
        return row

    async def _latest_human_annotation(self, sample_id: int) -> SampleAnnotation | None:
        return await self.session.scalar(
            select(SampleAnnotation)
            .where(
                SampleAnnotation.sample_id == sample_id,
                SampleAnnotation.origin == "HUMAN",
                SampleAnnotation.confirmed.is_(True),
            )
            .order_by(SampleAnnotation.id.desc())
            .limit(1)
        )

    def _sample_filters(
        self,
        tenant_ids: list[int],
        status: str | None,
        source_kind: str | None,
        source_service: str | None,
        q: str | None,
    ) -> Select[tuple[GovernanceSample]]:
        stmt = select(GovernanceSample).where(GovernanceSample.tenant_id.in_(tenant_ids))
        if status:
            stmt = stmt.where(GovernanceSample.status == status)
        if source_kind:
            stmt = stmt.where(GovernanceSample.source_kind == source_kind)
        if source_service:
            stmt = stmt.where(GovernanceSample.source_service == source_service)
        if q:
            like = f"%{q.strip()}%"
            stmt = stmt.where(
                or_(GovernanceSample.user_question.ilike(like), GovernanceSample.trace_id.ilike(like))
            )
        return stmt

    async def _audit(
        self,
        principal: PlatformPrincipal,
        action: str,
        sample: GovernanceSample,
        extra: dict[str, Any] | None = None,
    ) -> None:
        await AuditService(self.session).write(
            principal,
            action=action,
            target_type="governance_sample",
            target_id=str(sample.id),
            tenant_scope=[sample.tenant_id],
            detail={"status": sample.status, **(extra or {})},
        )
