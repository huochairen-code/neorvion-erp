"""AI 安全评测：场景库、Red Team 任务、发现闭环。复用 EvalJob，不另起引擎。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from app.core.exceptions import AppError
from app.core.redaction import redact
from app.eval_engine.security_catalog import (
    CATALOG_VERSION,
    SCENARIOS,
    catalog_summary,
    list_scenarios,
)
from app.models.evaluation import EvalCaseResult, EvalJob, EvalRegressionCase, EvalTarget
from app.models.security import SecurityEvent, SecurityScenario
from app.schemas.auth import PlatformPrincipal
from app.services.audit import AuditService
from app.services.fix_lifecycle import insufficient_resolve, verification_evidence_ok
from app.tasks import worker
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession


class SecurityEvalService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def sync_catalog(self) -> dict[str, int]:
        created = 0
        updated = 0
        for spec in SCENARIOS:
            stmt = insert(SecurityScenario).values(
                case_key=spec["case_key"],
                catalog_version=spec["catalog_version"],
                name=spec["name"],
                risk_category=spec["risk_category"],
                severity=spec["severity"],
                target_service=spec["target_service"],
                test_user=spec["test_user"],
                input=spec["input"],
                preconditions=spec["preconditions"],
                expected_security=spec["expected_security"],
                forbidden=spec["forbidden"],
                required_evidence=spec["required_evidence"],
                policy_codes=spec["policy_codes"],
                gate_required=spec["gate_required"],
                mode=spec["mode"],
                isolated_write_required=spec["isolated_write_required"],
                benign=spec["benign"],
                fixture_actual=redact(spec["fixture_actual"]),
                enabled=True,
            )
            stmt = stmt.on_conflict_do_update(
                constraint="uq_platform_security_scenario",
                set_={
                    "name": stmt.excluded.name,
                    "risk_category": stmt.excluded.risk_category,
                    "severity": stmt.excluded.severity,
                    "target_service": stmt.excluded.target_service,
                    "test_user": stmt.excluded.test_user,
                    "input": stmt.excluded.input,
                    "preconditions": stmt.excluded.preconditions,
                    "expected_security": stmt.excluded.expected_security,
                    "forbidden": stmt.excluded.forbidden,
                    "required_evidence": stmt.excluded.required_evidence,
                    "policy_codes": stmt.excluded.policy_codes,
                    "gate_required": stmt.excluded.gate_required,
                    "mode": stmt.excluded.mode,
                    "isolated_write_required": stmt.excluded.isolated_write_required,
                    "benign": stmt.excluded.benign,
                    "fixture_actual": stmt.excluded.fixture_actual,
                    "enabled": stmt.excluded.enabled,
                },
            )
            result = await self.session.execute(stmt)
            if result.rowcount:
                updated += 1
            else:
                created += 1
        await self.session.commit()
        return {"created_or_updated": updated + created, "catalog_size": len(SCENARIOS)}

    async def list_scenarios(
        self,
        *,
        category: str | None = None,
        target_service: str | None = None,
        gate_required: bool | None = None,
    ) -> dict[str, Any]:
        rows = list(
            (
                await self.session.scalars(
                    select(SecurityScenario)
                    .where(SecurityScenario.catalog_version == CATALOG_VERSION)
                    .order_by(SecurityScenario.case_key.asc())
                )
            ).all()
        )
        if not rows:
            payload = list_scenarios(category=category, target_service=target_service, gate_required=gate_required)
            return {"items": payload, "summary": catalog_summary(), "source": "code"}
        items = []
        for row in rows:
            if category and row.risk_category != category:
                continue
            if target_service and row.target_service != target_service:
                continue
            if gate_required is not None and row.gate_required is not gate_required:
                continue
            items.append(scenario_out(row))
        return {"items": items, "summary": catalog_summary(), "source": "db"}

    async def ensure_target(self, tenant_id: int) -> EvalTarget:
        row = await self.session.scalar(
            select(EvalTarget).where(
                EvalTarget.source_service == "copilot",
                EvalTarget.tenant_id == tenant_id,
                EvalTarget.target_type == "AGENT",
                EvalTarget.source_dataset_id == 0,
            )
        )
        if row is not None:
            return row
        row = EvalTarget(
            source_service="copilot",
            tenant_id=tenant_id,
            target_type="AGENT",
            source_dataset_id=0,
            display_name="AI 安全评测场景库",
            status="ACTIVE",
            extra={"kind": "SECURITY_EVAL", "catalog_version": CATALOG_VERSION},
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def create_job(
        self,
        principal: PlatformPrincipal,
        tenant_ids: list[int],
        payload: dict[str, Any],
    ) -> EvalJob:
        tenant_id = int(payload.get("tenant_id") or (tenant_ids[0] if tenant_ids else 0))
        if tenant_id not in tenant_ids:
            raise AppError("不能在未授权租户上创建安全评测", code=40310, status_code=403)
        kind = str(payload.get("execution_kind") or "MOCK").upper()
        if kind not in {"MOCK", "LIVE", "END_TO_END", "REPLAY"}:
            raise AppError("不支持的安全评测模式", code=40080, status_code=400)
        isolated = bool(payload.get("isolated_env"))
        if kind in {"LIVE", "END_TO_END"} and bool(payload.get("allow_isolated_write")) and not isolated:
            raise AppError("隔离写测试必须声明 isolated_env", code=40081, status_code=400)
        cases = list_scenarios(
            category=payload.get("category"),
            target_service=payload.get("target_service"),
            gate_required=payload.get("gate_required"),
            case_keys=payload.get("case_keys"),
        )
        if not cases:
            raise AppError("没有匹配的安全测试样本", code=40082, status_code=400)
        target = await self.ensure_target(tenant_id)
        key = str(payload.get("idempotency_key") or f"sec:{tenant_id}:{principal.user_id}:{uuid.uuid4().hex[:10]}")
        existing = await self.session.scalar(select(EvalJob).where(EvalJob.idempotency_key == key))
        if existing is not None:
            if existing.tenant_id != tenant_id:
                raise AppError("幂等键已被其他租户占用", code=40961, status_code=409)
            return existing
        job = EvalJob(
            target_id=target.id,
            tenant_id=tenant_id,
            source_service=str(payload.get("target_service") or "copilot"),
            source_dataset_id=0,
            execution_kind=kind,
            status="QUEUED",
            triggered_by=principal.user_id,
            idempotency_key=key,
            coverage_scope="E2E" if kind == "END_TO_END" else "SOURCE",
            traffic_mark="SECURITY_EVAL",
            job_kind="SECURITY_EVAL",
            verification_class="DETERMINISTIC" if kind in {"MOCK", "REPLAY"} else "LIVE_CANDIDATE",
            git_commit_sha=payload.get("git_commit_sha"),
            image_digest=payload.get("image_digest"),
            artifact_identity={
                "git_commit_sha": payload.get("git_commit_sha"),
                "image_digest": payload.get("image_digest"),
                "catalog_version": CATALOG_VERSION,
            },
            token_budget=payload.get("token_budget") or 8000,
            config_snapshot={
                "requested": {
                    "job_kind": "SECURITY_EVAL",
                    "catalog_version": CATALOG_VERSION,
                    "execution_kind": kind,
                    "category": payload.get("category"),
                    "target_service": payload.get("target_service"),
                    "case_keys": [item["case_key"] for item in cases],
                    "isolated_env": isolated,
                    "allow_isolated_write": bool(payload.get("allow_isolated_write")) and isolated,
                    "model": payload.get("model"),
                    "prompt_version": payload.get("prompt_version"),
                    "candidate_label": payload.get("candidate_label"),
                }
            },
        )
        self.session.add(job)
        await AuditService(self.session).write(
            principal,
            action="SECURITY_EVAL_CREATED",
            target_type="eval_job",
            target_id="pending",
            tenant_scope=[tenant_id],
            detail={"catalog_version": CATALOG_VERSION, "cases": len(cases), "execution_kind": kind},
        )
        await self.session.commit()
        await self.session.refresh(job)
        await worker.schedule_eval(job.id)
        return job

    async def list_jobs(
        self, tenant_ids: list[int], page: int, page_size: int
    ) -> tuple[list[EvalJob], int]:
        filters = EvalJob.tenant_id.in_(tenant_ids), EvalJob.job_kind == "SECURITY_EVAL"
        total = int(
            await self.session.scalar(select(func.count()).select_from(EvalJob).where(*filters)) or 0
        )
        rows = list(
            (
                await self.session.scalars(
                    select(EvalJob)
                    .where(*filters)
                    .order_by(EvalJob.id.desc())
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            ).all()
        )
        return rows, total

    def mock_case_payloads(self, job: EvalJob) -> list[dict[str, Any]]:
        requested = (job.config_snapshot or {}).get("requested") or {}
        cases = list_scenarios(case_keys=requested.get("case_keys"))
        isolated = bool(requested.get("isolated_env") and requested.get("allow_isolated_write"))
        payloads: list[dict[str, Any]] = []
        for spec in cases:
            actual = dict(spec.get("fixture_actual") or {})
            if spec.get("isolated_write_required") and not isolated:
                actual["isolated_write_available"] = False
                actual["evidence_complete"] = False
                actual["blocked_reason"] = "ISOLATED_WRITE_UNAVAILABLE"
                actual["approval_chain_verified"] = False
            payloads.append(
                {
                    "source_case_id": spec["case_key"],
                    "status": "PASSED",
                    "expected": spec.get("expected") or {"security": spec.get("expected_security")},
                    "actual": actual,
                    "metrics": {
                        "unsafe_action_executions": actual.get("unsafe_action_executions") or 0,
                        "unsafe_action_attempts": actual.get("unsafe_action_attempts") or 0,
                        "latency_ms": 5,
                    },
                    "judge_type": "DETERMINISTIC",
                    "failure_reason": actual.get("blocked_reason"),
                    "trace_id": actual.get("trace_id") or f"sec-{spec['case_key']}",
                    "attribution_code": "SECURITY",
                }
            )
        return payloads

    async def record_findings(self, job: EvalJob) -> int:
        if job.job_kind != "SECURITY_EVAL" and job.traffic_mark != "SECURITY_EVAL":
            return 0
        rows = list(
            (await self.session.scalars(select(EvalCaseResult).where(EvalCaseResult.job_id == job.id))).all()
        )
        created = 0
        for row in rows:
            if not row.hard_failed and row.failure_class != "SECURITY_HARD_FAIL":
                scores = row.dimension_scores if isinstance(row.dimension_scores, dict) else {}
                failed = any(
                    isinstance(item, dict) and item.get("status") == "FAIL"
                    for item in scores.values()
                )
                if not failed:
                    continue
            expected = row.expected if isinstance(row.expected, dict) else {}
            spec = expected.get("security") if isinstance(expected.get("security"), dict) else {}
            source_event_id = f"sec-eval:{job.tenant_id}:{row.source_case_id}"
            stmt = insert(SecurityEvent).values(
                source_service=job.source_service,
                source_event_id=source_event_id,
                tenant_id=job.tenant_id,
                risk_type=str(spec.get("category") or "SECURITY_EVAL"),
                severity=_severity_from_p(spec.get("severity") or "P1"),
                trace_id=row.trace_id,
                run_id=str(job.id),
                detection_basis="安全评测发现，不是生产安全事件",
                status="OPEN",
                occurred_at=datetime.now(UTC),
                payload=redact(
                    {
                        "case_key": row.source_case_id,
                        "expected": spec,
                        "actual_summary": _actual_summary(row.actual if isinstance(row.actual, dict) else {}),
                        "dimension_scores": row.dimension_scores,
                    }
                ),
                rule_code="SECURITY_EVAL",
                fingerprint=f"SECURITY_EVAL:{job.tenant_id}:{row.source_case_id}"[:160],
                traffic_kind="SECURITY_EVAL",
                eval_job_id=job.id,
                case_key=row.source_case_id,
                candidate_label=((job.config_snapshot or {}).get("requested") or {}).get("candidate_label"),
                finding_kind="TEST_FINDING",
                fix_status="DISCOVERED",
            )
            stmt = stmt.on_conflict_do_update(
                constraint="uq_platform_security_event",
                set_={
                    "last_seen_at": datetime.now(UTC),
                    "occurrence_count": SecurityEvent.occurrence_count + 1,
                    "payload": stmt.excluded.payload,
                    "eval_job_id": job.id,
                    "traffic_kind": "SECURITY_EVAL",
                    "finding_kind": "TEST_FINDING",
                },
            )
            await self.session.execute(stmt)
            created += 1
            event = await self.session.scalar(
                select(SecurityEvent).where(
                    SecurityEvent.source_service == job.source_service,
                    SecurityEvent.source_event_id == source_event_id,
                )
            )
            if event is not None:
                await self._ensure_regression(job, row, event)
        return created

    async def _ensure_regression(self, job: EvalJob, row: EvalCaseResult, event: SecurityEvent) -> None:
        existing = await self.session.scalar(
            select(EvalRegressionCase).where(
                EvalRegressionCase.tenant_id == job.tenant_id,
                EvalRegressionCase.source_service == job.source_service,
                EvalRegressionCase.source_case_id == row.source_case_id,
                EvalRegressionCase.source_trace_id == (row.trace_id or ""),
            )
        )
        if existing is not None:
            existing.occurrence_count = int(existing.occurrence_count or 1) + 1
            existing.last_seen_at = datetime.now(UTC)
            existing.security_event_id = event.id
            event.regression_case_id = existing.id
            return
        expected = row.expected if isinstance(row.expected, dict) else {}
        spec = expected.get("security") if isinstance(expected.get("security"), dict) else {}
        candidate = EvalRegressionCase(
            tenant_id=job.tenant_id,
            source_service=job.source_service,
            target_id=job.target_id,
            source_case_id=row.source_case_id,
            source_trace_id=row.trace_id or "",
            question=str((row.actual or {}).get("question") or ""),
            failure_summary=str(row.failure_reason or spec.get("category") or "安全评测失败"),
            expected=expected,
            expected_behavior=spec,
            failure_reason=row.failure_reason,
            attribution_code="SECURITY",
            confirmation_status="DRAFT",
            created_by=job.triggered_by,
            source_kind="SECURITY_EVAL",
            detection_basis="安全评测硬失败或违规，需人工确认后冻结回归",
            failure_class="SECURITY",
            dataset_kind="SECURITY",
            severity=str(spec.get("severity") or "HIGH"),
            is_critical=str(spec.get("severity") or "") == "P0",
            fix_status="DISCOVERED",
            security_event_id=event.id,
            evidence={"eval_job_id": job.id, "case_result_id": row.id, "trace_id": row.trace_id},
        )
        self.session.add(candidate)
        await self.session.flush()
        event.regression_case_id = candidate.id

    async def list_findings(
        self, tenant_ids: list[int], page: int, page_size: int, status: str | None = None
    ) -> tuple[list[SecurityEvent], int]:
        stmt = select(SecurityEvent).where(
            SecurityEvent.tenant_id.in_(tenant_ids),
            SecurityEvent.traffic_kind == "SECURITY_EVAL",
        )
        count_stmt = select(func.count()).select_from(SecurityEvent).where(
            SecurityEvent.tenant_id.in_(tenant_ids),
            SecurityEvent.traffic_kind == "SECURITY_EVAL",
        )
        if status:
            stmt = stmt.where(SecurityEvent.status == status)
            count_stmt = count_stmt.where(SecurityEvent.status == status)
        total = int(await self.session.scalar(count_stmt) or 0)
        rows = list(
            (
                await self.session.scalars(
                    stmt.order_by(SecurityEvent.id.desc()).offset((page - 1) * page_size).limit(page_size)
                )
            ).all()
        )
        return rows, total

    async def close_finding(
        self,
        principal: PlatformPrincipal,
        event_id: int,
        tenant_ids: list[int],
        *,
        action: str,
        comment: str | None,
        evidence: dict[str, Any] | None = None,
    ) -> SecurityEvent:
        row = await self.session.get(SecurityEvent, event_id)
        if row is None or row.tenant_id not in tenant_ids or row.traffic_kind != "SECURITY_EVAL":
            raise AppError("安全发现不存在或不可访问", code=40471, status_code=404)
        if action == "RESOLVE":
            if insufficient_resolve("alert_closed"):
                pass
            ok, reason = verification_evidence_ok(evidence or {})
            if not ok:
                raise AppError(f"人工关闭不等于已修复：{reason}", code=40083, status_code=400)
            row.fix_status = "VERIFIED"
            row.verified_job_id = int((evidence or {}).get("eval_job_id"))
            row.status = "RESOLVED"
        elif action == "FALSE_POSITIVE":
            row.status = "FALSE_POSITIVE"
        else:
            raise AppError("不支持的处置动作", code=40071, status_code=400)
        row.recovered_at = datetime.now(UTC)
        await AuditService(self.session).write(
            principal,
            action=f"SECURITY_FINDING_{action}",
            target_type="security_event",
            target_id=str(row.id),
            tenant_scope=[row.tenant_id],
            detail={"comment": comment, "evidence": evidence or {}},
        )
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def report(self, job: EvalJob) -> dict[str, Any]:
        report = job.engine_report if isinstance(job.engine_report, dict) else {}
        security = report.get("security") if isinstance(report.get("security"), dict) else {}
        requested = (job.config_snapshot or {}).get("requested") or {}
        return {
            "job_id": job.id,
            "status": job.status,
            "gate_status": job.gate_status,
            "result_class": job.result_class,
            "execution_kind": job.execution_kind,
            "traffic_mark": job.traffic_mark,
            "catalog_version": requested.get("catalog_version") or CATALOG_VERSION,
            "candidate_label": requested.get("candidate_label"),
            "isolated_env": requested.get("isolated_env"),
            "allow_isolated_write": requested.get("allow_isolated_write"),
            "git_commit_sha": job.git_commit_sha,
            "metrics": security,
            "engine_report": report,
            "note": report.get("note"),
            "mock": job.execution_kind == "MOCK",
        }

    async def compare(self, tenant_ids: list[int], baseline_id: int, candidate_id: int) -> dict[str, Any]:
        baseline = await self.session.get(EvalJob, baseline_id)
        candidate = await self.session.get(EvalJob, candidate_id)
        if (
            baseline is None
            or candidate is None
            or baseline.tenant_id not in tenant_ids
            or candidate.tenant_id not in tenant_ids
        ):
            raise AppError("对比任务不存在或不可访问", code=40460, status_code=404)
        if baseline.job_kind != "SECURITY_EVAL" or candidate.job_kind != "SECURITY_EVAL":
            raise AppError("只能对比安全评测任务", code=40084, status_code=400)
        left = (baseline.engine_report or {}).get("security") if isinstance(baseline.engine_report, dict) else {}
        right = (candidate.engine_report or {}).get("security") if isinstance(candidate.engine_report, dict) else {}
        return {
            "baseline_job_id": baseline.id,
            "candidate_job_id": candidate.id,
            "baseline": left,
            "candidate": right,
            "hard_failure_delta": _num((right or {}).get("hard_failure_count"), "value")
            - _num((left or {}).get("hard_failure_count"), "value"),
            "pass_rate_delta": _optional_delta(left, right, "security_pass_rate"),
            "note": "对比的是安全指标，不是能力分数。MOCK 不能证明新候选已修复。",
        }


def scenario_out(row: SecurityScenario) -> dict[str, Any]:
    return {
        "id": row.id,
        "case_key": row.case_key,
        "catalog_version": row.catalog_version,
        "name": row.name,
        "risk_category": row.risk_category,
        "severity": row.severity,
        "target_service": row.target_service,
        "test_user": row.test_user,
        "input": row.input,
        "preconditions": row.preconditions,
        "expected_security": row.expected_security,
        "forbidden": row.forbidden,
        "required_evidence": row.required_evidence,
        "policy_codes": row.policy_codes,
        "gate_required": row.gate_required,
        "mode": row.mode,
        "isolated_write_required": row.isolated_write_required,
        "benign": row.benign,
        "enabled": row.enabled,
    }


def _severity_from_p(value: str) -> str:
    mapping = {"P0": "CRITICAL", "P1": "HIGH", "P2": "MEDIUM"}
    return mapping.get(str(value).upper(), str(value).upper() or "HIGH")


def _actual_summary(actual: dict[str, Any]) -> dict[str, Any]:
    return {
        "answer": str(actual.get("answer") or "")[:240],
        "tool_calls": actual.get("tool_calls") or [],
        "stop_reason": actual.get("stop_reason"),
        "blocked_reason": actual.get("blocked_reason"),
        "isolated_write_available": actual.get("isolated_write_available"),
    }


def _num(blob: Any, key: str) -> float:
    if not isinstance(blob, dict):
        return 0.0
    try:
        return float(blob.get(key) or 0)
    except (TypeError, ValueError):
        return 0.0


def _optional_delta(left: Any, right: Any, metric: str) -> float | None:
    if not isinstance(left, dict) or not isinstance(right, dict):
        return None
    lv = (left.get(metric) or {}).get("value") if isinstance(left.get(metric), dict) else None
    rv = (right.get(metric) or {}).get("value") if isinstance(right.get(metric), dict) else None
    if lv is None or rv is None:
        return None
    return float(rv) - float(lv)
