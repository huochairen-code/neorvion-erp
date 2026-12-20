"""治理报告。只使用已入库的真实统计，LLM 失败时仍输出确定性报告。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.models.data import MetricSnapshot, SyncJob
from app.models.evaluation import EvalJob, EvalPlan, EvalRegressionCase
from app.models.governance import GovernanceReport, QualityGateResult, ReleaseAssessment
from app.models.security import RiskAlert, SecurityEvent
from app.schemas.auth import PlatformPrincipal
from app.services.audit import AuditService


class GovernanceReportService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_reports(
        self, tenant_ids: list[int], page: int, page_size: int
    ) -> tuple[list[GovernanceReport], int]:
        rows = list(
            (
                await self.session.scalars(
                    select(GovernanceReport).order_by(GovernanceReport.id.desc())
                )
            ).all()
        )
        scoped = [row for row in rows if not row.tenant_ids or any(tid in tenant_ids for tid in row.tenant_ids)]
        total = len(scoped)
        start = (page - 1) * page_size
        return scoped[start : start + page_size], total

    async def get(self, report_id: int, tenant_ids: list[int]) -> GovernanceReport:
        row = await self.session.get(GovernanceReport, report_id)
        if row is None:
            raise AppError("报告不存在", code=40483, status_code=404)
        if row.tenant_ids and not any(tid in tenant_ids for tid in row.tenant_ids):
            raise AppError("报告不存在或不可访问", code=40483, status_code=404)
        return row

    async def generate(
        self,
        principal: PlatformPrincipal,
        tenant_ids: list[int],
        *,
        period_kind: str,
        window_start: datetime | None = None,
        window_end: datetime | None = None,
    ) -> GovernanceReport:
        kind = period_kind.upper()
        if kind not in {"DAILY", "WEEKLY", "CUSTOM"}:
            raise AppError("报告周期无效", code=40087, status_code=400)
        start, end = _window(kind, window_start, window_end)
        key = f"report:{kind}:{start.isoformat()}:{','.join(str(i) for i in sorted(tenant_ids))}"[:160]
        existing = await self.session.scalar(
            select(GovernanceReport).where(GovernanceReport.idempotency_key == key)
        )
        if existing is not None:
            return existing
        row = GovernanceReport(
            title=_title(kind, start, end),
            period_kind=kind,
            window_start=start,
            window_end=end,
            tenant_ids=tenant_ids,
            status="RUNNING",
            idempotency_key=key,
            generated_by=principal.user_id,
        )
        self.session.add(row)
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            found = await self.session.scalar(
                select(GovernanceReport).where(GovernanceReport.idempotency_key == key)
            )
            if found is None:
                raise AppError("报告创建冲突", code=40983, status_code=409)
            return found
        await self.session.refresh(row)
        try:
            stats, gaps = await self._collect(tenant_ids, start, end)
            row.stats = stats
            row.data_gaps = gaps
            row.content_markdown = render_report(row.title, start, end, stats, gaps)
            row.status = "SUCCESS"
            row.finished_at = datetime.now(UTC)
        except Exception as exc:
            row.status = "FAILED"
            row.error_message = str(exc)[:500]
            row.finished_at = datetime.now(UTC)
        await AuditService(self.session).write(
            principal,
            action="GOVERNANCE_REPORT_GENERATED",
            target_type="governance_report",
            target_id=str(row.id),
            tenant_scope=tenant_ids,
            detail={"status": row.status, "period_kind": kind},
        )
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def dispatch_daily(self, tenant_ids: list[int]) -> int | None:
        if not tenant_ids:
            return None
        principal = PlatformPrincipal(
            user_id=0,
            email="platform-scheduler@system",
            display_name="Platform Scheduler",
            platform_role="ADMIN",
            is_platform_admin=True,
            status="ACTIVE",
            permissions=["audit:read"],
        )
        report = await self.generate(principal, tenant_ids, period_kind="DAILY")
        return report.id

    async def _collect(
        self, tenant_ids: list[int], start: datetime, end: datetime
    ) -> tuple[dict[str, Any], list[str]]:
        gaps: list[str] = []
        sync_total = int(
            await self.session.scalar(
                select(func.count()).select_from(SyncJob).where(SyncJob.created_at >= start, SyncJob.created_at < end)
            )
            or 0
        )
        sync_failed = int(
            await self.session.scalar(
                select(func.count())
                .select_from(SyncJob)
                .where(
                    SyncJob.created_at >= start,
                    SyncJob.created_at < end,
                    SyncJob.status.in_({"FAILED", "PARTIAL"}),
                )
            )
            or 0
        )
        jobs = list(
            (
                await self.session.scalars(
                    select(EvalJob).where(
                        EvalJob.tenant_id.in_(tenant_ids),
                        EvalJob.created_at >= start,
                        EvalJob.created_at < end,
                    )
                )
            ).all()
        )
        plans = int(
            await self.session.scalar(
                select(func.count())
                .select_from(EvalPlan)
                .where(EvalPlan.tenant_id.in_(tenant_ids), EvalPlan.enabled.is_(True))
            )
            or 0
        )
        gates = list(
            (
                await self.session.scalars(
                    select(QualityGateResult).where(
                        QualityGateResult.tenant_id.in_(tenant_ids),
                        QualityGateResult.created_at >= start,
                        QualityGateResult.created_at < end,
                    )
                )
            ).all()
        )
        releases = list(
            (
                await self.session.scalars(
                    select(ReleaseAssessment).where(
                        ReleaseAssessment.tenant_id.in_(tenant_ids),
                        ReleaseAssessment.created_at >= start,
                        ReleaseAssessment.created_at < end,
                    )
                )
            ).all()
        )
        drafts = int(
            await self.session.scalar(
                select(func.count())
                .select_from(EvalRegressionCase)
                .where(
                    EvalRegressionCase.tenant_id.in_(tenant_ids),
                    EvalRegressionCase.confirmation_status == "DRAFT",
                    EvalRegressionCase.created_at >= start,
                    EvalRegressionCase.created_at < end,
                )
            )
            or 0
        )
        confirmed = int(
            await self.session.scalar(
                select(func.count())
                .select_from(EvalRegressionCase)
                .where(
                    EvalRegressionCase.tenant_id.in_(tenant_ids),
                    EvalRegressionCase.confirmation_status == "CONFIRMED",
                    EvalRegressionCase.confirmed_at >= start,
                    EvalRegressionCase.confirmed_at < end,
                )
            )
            or 0
        )
        still_open = int(
            await self.session.scalar(
                select(func.count())
                .select_from(EvalRegressionCase)
                .where(
                    EvalRegressionCase.tenant_id.in_(tenant_ids),
                    EvalRegressionCase.confirmation_status == "DRAFT",
                )
            )
            or 0
        )
        events_open = int(
            await self.session.scalar(
                select(func.count())
                .select_from(SecurityEvent)
                .where(SecurityEvent.tenant_id.in_(tenant_ids), SecurityEvent.status == "OPEN")
            )
            or 0
        )
        events_new = int(
            await self.session.scalar(
                select(func.count())
                .select_from(SecurityEvent)
                .where(
                    SecurityEvent.tenant_id.in_(tenant_ids),
                    SecurityEvent.occurred_at >= start,
                    SecurityEvent.occurred_at < end,
                )
            )
            or 0
        )
        alerts = int(
            await self.session.scalar(
                select(func.count())
                .select_from(RiskAlert)
                .where(
                    RiskAlert.tenant_id.in_(tenant_ids),
                    RiskAlert.created_at >= start,
                    RiskAlert.created_at < end,
                )
            )
            or 0
        )
        metric_rows = list(
            (
                await self.session.scalars(
                    select(MetricSnapshot).where(
                        MetricSnapshot.tenant_id.in_(tenant_ids),
                        MetricSnapshot.captured_at >= start,
                        MetricSnapshot.captured_at < end,
                    )
                )
            ).all()
        )
        if not metric_rows:
            gaps.append("本窗口没有指标快照，可能尚未同步")
        if not jobs:
            gaps.append("本窗口没有评测任务")
        success_jobs = [job for job in jobs if job.status == "SUCCESS"]
        failed_jobs = [job for job in jobs if job.status == "FAILED"]
        tokens_actual = 0
        tokens_estimated = 0
        for job in jobs:
            actual = job.actual_usage or {}
            estimated = job.estimated_usage or {}
            tokens_actual += int(actual.get("total_tokens") or 0)
            tokens_estimated += int(estimated.get("token_budget") or 0)
        stats = {
            "sync_jobs": sync_total,
            "sync_unhealthy": sync_failed,
            "eval_plans_enabled": plans,
            "eval_jobs": len(jobs),
            "eval_success": len(success_jobs),
            "eval_failed": len(failed_jobs),
            "gate_passed": sum(1 for item in gates if item.status == "PASSED"),
            "gate_failed": sum(1 for item in gates if item.status == "FAILED"),
            "gate_inconclusive": sum(1 for item in gates if item.status == "INCONCLUSIVE"),
            "releases": [
                {"id": item.id, "name": item.name, "status": item.status} for item in releases
            ],
            "new_draft_cases": drafts,
            "confirmed_cases": confirmed,
            "open_draft_cases": still_open,
            "security_new": events_new,
            "security_open": events_open,
            "alerts": alerts,
            "tokens_actual": tokens_actual,
            "tokens_estimated": tokens_estimated,
            "metric_snapshot_count": len(metric_rows),
            "sample_scope": {
                "tenant_ids": tenant_ids,
                "job_ids": [job.id for job in jobs[:50]],
            },
        }
        return stats, gaps


def _window(
    kind: str, start: datetime | None, end: datetime | None
) -> tuple[datetime, datetime]:
    now = datetime.now(UTC)
    if kind == "CUSTOM":
        if start is None or end is None:
            raise AppError("自定义报告必须提供起止时间", code=40088, status_code=400)
        return start, end
    if kind == "WEEKLY":
        end = datetime(now.year, now.month, now.day, tzinfo=UTC)
        return end - timedelta(days=7), end
    end = datetime(now.year, now.month, now.day, tzinfo=UTC)
    return end - timedelta(days=1), end


def _title(kind: str, start: datetime, end: datetime) -> str:
    label = {"DAILY": "日报", "WEEKLY": "周报", "CUSTOM": "自定义报告"}[kind]
    return f"Platform 治理{label} {start.date()} ~ {end.date()}"


def render_report(
    title: str,
    start: datetime,
    end: datetime,
    stats: dict[str, Any],
    gaps: list[str],
) -> str:
    releases = stats.get("releases") or []
    release_lines = (
        "\n".join(f"- #{item['id']} {item['name']}: {item['status']}" for item in releases)
        or "- 本窗口无发布评估"
    )
    gap_lines = "\n".join(f"- {item}" for item in gaps) if gaps else "- 无"
    return f"""# {title}

- 统计窗口（UTC）：`{start.isoformat()}` ~ `{end.isoformat()}`
- 租户范围：{stats.get("sample_scope", {}).get("tenant_ids")}
- 数据来源：Platform 已同步的 MetricSnapshot / EvalJob / SecurityEvent / SyncJob
- AI 辅助：否。本报告由确定性模板生成，未改写原始指标。

## 数据与运行质量

- 同步任务：{stats.get("sync_jobs")}（失败/部分失败 {stats.get("sync_unhealthy")}）
- 指标快照条数：{stats.get("metric_snapshot_count")}
- 实际 Token（来自评测任务 actual_usage，不是账单）：{stats.get("tokens_actual")}
- 估算 Token 预算：{stats.get("tokens_estimated")}

## 评测质量

- 启用中的持续评测计划：{stats.get("eval_plans_enabled")}
- 评测任务：{stats.get("eval_jobs")}（成功 {stats.get("eval_success")}，失败 {stats.get("eval_failed")}）
- 质量门禁：通过 {stats.get("gate_passed")}，失败 {stats.get("gate_failed")}，证据不足 {stats.get("gate_inconclusive")}
- 新增候选案例：{stats.get("new_draft_cases")}
- 本窗口确认：{stats.get("confirmed_cases")}
- 仍待确认草稿：{stats.get("open_draft_cases")}

## 发布评估

{release_lines}

## 安全治理

- 新增风险事件：{stats.get("security_new")}
- 未关闭风险：{stats.get("security_open")}
- 告警：{stats.get("alerts")}
- 说明：风险关闭不等于安全评测通过。

## 缺失与口径

{gap_lines}
"""
