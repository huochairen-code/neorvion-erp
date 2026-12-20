"""跨服务统一 Memory API。身份必须来自已验证的双 Token，不能只信请求体。"""

from fastapi import APIRouter, Header

from app.api.deps import MemoryDualContext, MemoryDualDb
from app.core.exceptions import AppError
from app.memory.gateway import MemoryGateway
from app.models.memory import MemoryScope
from app.schemas.common import ApiResponse, ok
from neorvion_memory.dto import MemoryCandidateRequest, MemoryQueryRequest

router = APIRouter(prefix="/internal/memory", tags=["internal-memory"])


def _reject_spoofed_identity(payload: dict, caller) -> None:
    for key in ("tenant_id", "user_id", "service_id"):
        if key in payload and payload[key] not in {None, "", caller.tenant_id, caller.user_id, caller.service_id}:
            if key == "tenant_id" and payload[key] != caller.tenant_id:
                raise AppError("禁止在请求体中伪造租户", code=40387, status_code=403)
            if key == "user_id" and payload[key] != caller.user_id:
                raise AppError("禁止在请求体中伪造用户", code=40387, status_code=403)
            if key == "service_id" and payload[key] != caller.service_id:
                raise AppError("禁止在请求体中伪造服务身份", code=40387, status_code=403)


@router.post("/query", response_model=ApiResponse[dict])
async def query_memories(
    payload: MemoryQueryRequest,
    caller: MemoryDualContext,
    db: MemoryDualDb,
    x_request_id: str | None = Header(default=None, alias="X-Request-ID"),
):
    _reject_spoofed_identity(payload.model_dump(), caller)
    if (payload.scene or "").upper() == MemoryScope.GLOBAL.value:
        raise AppError("不开放跨租户全局记忆", code=40094, status_code=400)
    gateway = MemoryGateway(db, caller)
    items, used_tokens, reason = await gateway.query(
        task_type=payload.task_type,
        scene=payload.scene,
        memory_keys=payload.memory_keys,
        memory_types=payload.memory_types,
        limit=payload.limit,
        token_budget=payload.token_budget,
        request_id=x_request_id or payload.request_id,
    )
    await db.commit()
    return ok(
        {
            "items": [item.model_dump() for item in items],
            "used_tokens": used_tokens,
            "degraded": False,
            "degrade_reason": reason,
        }
    )


@router.post("/candidates", response_model=ApiResponse[dict])
async def submit_candidate(
    payload: MemoryCandidateRequest,
    caller: MemoryDualContext,
    db: MemoryDualDb,
    x_request_id: str | None = Header(default=None, alias="X-Request-ID"),
):
    _reject_spoofed_identity(payload.model_dump(), caller)
    gateway = MemoryGateway(db, caller)
    result = await gateway.submit_candidate(
        memory_key=payload.memory_key,
        content=payload.content,
        structured_value=payload.structured_value,
        request_id=x_request_id or payload.request_id,
        source_event_id=payload.source_event_id,
    )
    return ok(result)
