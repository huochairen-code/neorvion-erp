"""启动时写入数据源与默认规则。已存在则更新 URL，不覆盖人工改过的规则阈值。"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.data import DataSource
from app.models.security import RiskRule
from app.services.security import DEFAULT_RULES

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
    await session.commit()
