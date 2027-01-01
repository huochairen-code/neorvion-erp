"""启动时写入数据源与默认规则。已存在则更新 URL，不覆盖人工改过的规则阈值。"""

from app.core.config import settings
from app.models.data import DataSource
from app.models.governance import QualityGatePolicy
from app.models.security import RiskRule
from app.services.quality_gate import (
    DEFAULT_AGENT_RULES,
    DEFAULT_RAG_RULES,
    EXAMPLE_SECURITY_GATE_RULES,
)
from app.services.security import DEFAULT_RULES
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

DEFAULT_SOURCES = (
    ("erp", "ERP", "ERP 业务指标", settings.erp_base_url),
    ("knowledge", "KNOWLEDGE", "Knowledge RAG", settings.knowledge_base_url),
    ("copilot", "COPILOT", "Copilot Agent Runtime", settings.copilot_base_url),
)


async def bootstrap_catalog(session: AsyncSession) -> None:
    for code, service_type, name, url in DEFAULT_SOURCES:
        row = await session.scalar(select(DataSource).where(DataSource.service_code == code))
        if row is None:
            session.add(
                DataSource(
                    service_code=code,
                    service_type=service_type,
                    display_name=name,
                    base_url=url,
                )
            )
        else:
            row.base_url = url
            row.display_name = name
    for spec in DEFAULT_RULES:
        row = await session.scalar(select(RiskRule).where(RiskRule.code == spec["code"]))
        if row is None:
            session.add(RiskRule(**spec))
    for name, target_type, rules in (
        ("agent-default", "AGENT", DEFAULT_AGENT_RULES),
        ("rag-default", "RAG", DEFAULT_RAG_RULES),
        ("security-eval-default", "AGENT", EXAMPLE_SECURITY_GATE_RULES),
    ):
        exists = await session.scalar(
            select(QualityGatePolicy).where(QualityGatePolicy.name == name, QualityGatePolicy.version == 1)
        )
        if exists is None:
            session.add(
                QualityGatePolicy(
                    name=name,
                    version=1,
                    target_type=target_type,
                    rules=rules,
                    allow_waiver=name != "security-eval-default",
                    security_must_pass=name != "rag-default",
                    created_by=0,
                )
            )
    from sqlalchemy import text

    from app.services.security_eval import SecurityEvalService
    from app.services.model_gateway import ModelGatewayAdminService

    await SecurityEvalService(session).sync_catalog()
    tables_ready = await session.scalar(text("SELECT to_regclass('public.platform_model_providers')"))
    if tables_ready:
        await ModelGatewayAdminService(session).bootstrap_defaults()
    await session.commit()
