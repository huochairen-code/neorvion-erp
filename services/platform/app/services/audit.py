from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redaction import redact
from app.models.security import PlatformAuditLog
from app.schemas.auth import PlatformPrincipal


class AuditService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def write(
        self,
        principal: PlatformPrincipal,
        *,
        action: str,
        target_type: str,
        target_id: str,
        tenant_scope: list[int] | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        self.session.add(
            PlatformAuditLog(
                actor_user_id=principal.user_id,
                action=action,
                target_type=target_type,
                target_id=str(target_id),
                tenant_scope=tenant_scope,
                detail=redact(detail or {}),
            )
        )
